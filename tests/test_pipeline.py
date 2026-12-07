import asyncio

import pytest

from geometa_overlay import analyzer, scoring
from geometa_overlay.analyzer import Analyzer, finalize
from geometa_overlay.geo import geoguessr_score, haversine_km
from geometa_overlay.providers import Usage
from geometa_overlay.settings import DEFAULTS, build_settings, deep_merge


def seen(**kw):
    base = {"is_street_view": True, "driving_side": "unknown", "scripts": [], "features": [], "guess": "unknown"}
    return {**base, **kw}


def test_unique_feature_wins(features):
    v = scoring.score(seen(features=[{"id": "bollards.red_rect", "certainty": "high"}]), features)
    assert v.country == "Poland"
    shared = scoring.score(seen(features=[{"id": "poles.shared", "certainty": "high"}]), features)
    assert v.confidence > shared.confidence  # a unique feature weighs more than one shared by 6 countries


def test_driving_side_filter(features):
    v = scoring.score(seen(driving_side="left", features=[{"id": "plates.yellow_rear", "certainty": "high"}]), features)
    assert v.country == "United Kingdom (UK)"  # the Netherlands drive on the right


def test_unknown_ids_are_ignored(features):
    v = scoring.score(seen(features=[{"id": "made.up", "certainty": "high"}], guess="Japan"), features)
    assert v.country == "Japan"


def test_finalize_dot_has_priority(features):
    verdict = scoring.score(seen(features=[{"id": "poles.shared", "certainty": "high"}], guess="Germany"), features)
    assert verdict.country == "Germany"
    loc = {"candidates": [{"country": "Germany", "lat": 52.23, "lon": 21.01, "place": "Warsaw", "probability": 0.6}],
           "clues": []}
    f = finalize(seen(), verdict, loc)
    assert f.country == "Poland"            # the dot lies in Poland, whatever the model wrote
    assert f.corrected_from == "Germany"
    assert f.points and f.points[0]["place"] == "Warsaw"


def test_finalize_without_locate(features):
    verdict = scoring.score(seen(guess="Japan"), features)
    f = finalize(seen(), verdict, None)
    assert f.country == "Japan" and f.places == [] and f.corrected_from is None


def test_finalize_without_catalog():
    loc = {"candidates": [{"country": "Germany", "lat": 52.23, "lon": 21.01, "place": "Warsaw", "probability": 0.6}],
           "clues": []}
    f = finalize({}, None, loc)
    assert f.country == "Poland" and f.corrected_from is None and f.metas == [] and f.others == []
    assert finalize({}, None, None).country == "unknown"


def test_geo():
    km = haversine_km(52.2297, 21.0122, 52.52, 13.405)  # Warsaw - Berlin
    assert 510 < km < 525
    assert geoguessr_score(0) == 5000
    assert geoguessr_score(5000) < geoguessr_score(100) < 5000


def test_locate_prompt():
    full, brief = analyzer.locate_prompt(), analyzer.locate_prompt(brief=True)
    assert "nearest notable city" in full and "nearest notable city" in brief
    assert "Up to 3 candidates" in full and "Exactly 1 candidate" in brief
    assert "{" not in full.replace("{...}", "")


class FakeProvider:
    def __init__(self, answer, usage=None):
        self.answer, self.usage, self.calls = answer, usage or Usage(input_tokens=100, output_tokens=10, calls=1), []
        self.label = "fake"
        self.images = []

    def prewarm(self):
        pass

    async def ask(self, b64, text):
        self.calls.append(text)
        self.images.append([b64] if isinstance(b64, str) else list(b64))
        return self.answer, self.usage

    async def close(self):
        pass


def run_with(tmp_path, features, monkeypatch, speed, accuracy, loc_answers=None, eyes_answer=None, meta_only=False):
    """Runs the analyzer with fake providers, made on demand.

    loc_answers: answers of the map-spot providers in the order they are made (the looks,
    then the second look); the last one repeats. Returns (final, [eyes], [locate], analyzer)."""
    from PIL import Image
    img = Image.new("RGB", (64, 48), "gray")
    settings = build_settings(deep_merge(DEFAULTS, {"speed": speed, "accuracy": accuracy, "meta_only": meta_only}),
                              tmp_path)
    eyes_answer = eyes_answer or seen(features=[{"id": "bollards.red_rect", "certainty": "high"}])
    loc_answers = list(loc_answers or [KRAKOW])
    eyes, locs = [], []

    def make(st, prof, system, schema, cache):
        if schema is analyzer.EYES_SCHEMA:
            eyes.append(FakeProvider(eyes_answer))
            return eyes[-1]
        locs.append(FakeProvider(loc_answers[min(len(locs), len(loc_answers) - 1)]))
        return locs[-1]

    monkeypatch.setattr(analyzer, "make_provider", make)
    an = Analyzer(settings, features=features)
    return asyncio.run(an.run(img)), eyes, locs, an


CHECKED = {"google_car": "", "road": "", "bollards": "", "poles": "far: concrete pole", "signs_plates": "",
           "language": "", "sun_shadows": "", "landscape": "flat fields"}
KRAKOW = {"is_street_view": True, "checklist": CHECKED,
          "candidates": [{"country": "Poland", "lat": 50.06, "lon": 19.94, "place": "Krakow", "probability": 0.7}],
          "clues": []}


def test_low_accuracy_has_no_catalog_but_still_checks_metas(tmp_path, features, monkeypatch):
    final, eyes, locs, an = run_with(tmp_path, features, monkeypatch, 5, 1)
    assert not eyes                                     # no 30k-token catalog at all
    assert final.country == "Poland" and final.places[0]["place"] == "Krakow"
    assert final.checklist == {"poles": "far: concrete pole", "landscape": "flat fields"}
    assert final.usage.calls == 1 and "Hint" not in locs[0].calls[0]
    assert "checklist" in analyzer.locate_prompt() and "far" in analyzer.locate_prompt()


def test_no_catalog_and_no_street_view(tmp_path, features, monkeypatch):
    nothing = {"is_street_view": False, "checklist": CHECKED, "candidates": [], "clues": []}
    final, *_ = run_with(tmp_path, features, monkeypatch, 5, 2, [nothing])
    assert final is None


@pytest.mark.parametrize("speed,accuracy,hint", [(3, 3, True), (4, 3, True), (5, 3, False)])
def test_catalog_and_spot(tmp_path, features, monkeypatch, speed, accuracy, hint):
    final, eyes, locs, an = run_with(tmp_path, features, monkeypatch, speed, accuracy)
    plan = an.plan
    assert final.country == "Poland" and final.places[0]["place"] == "Krakow" and final.metas
    assert len(eyes) == len(plan.eyes_looks) and len(locs) == plan.votes + (1 if plan.second_looks else 0)
    assert final.usage.calls == len(eyes) + plan.votes + plan.second_looks
    assert ("Hint" in locs[0].calls[0]) == hint   # one after another: the locator gets the meta hint
    assert "enlarged" in locs[1].calls[0]          # the second look of accuracy 3 is the zoomed centre


def test_closer_looks_grow_with_accuracy():
    from geometa_overlay.plan import make_plan
    views = [set(make_plan(5, a).eyes_looks) | set(make_plan(5, a).looks) for a in range(1, 6)]
    assert views[0] == {"full"} and "center" in views[1] and "far" in views[3]
    assert all(a < b for a, b in zip(views, views[1:]) if a != b) and views[4] >= views[3]


def test_maximum_does_everything(tmp_path, features, monkeypatch):
    # speed 2, accuracy 5: catalog on five parts, six looks, then a second look
    final, eyes, locs, an = run_with(tmp_path, features, monkeypatch, 2, 5)
    assert len(eyes) == 5 and all(len(e.calls) == 1 for e in eyes)
    assert any("horizon" in e.calls[0] for e in eyes)              # the far distance gets its own pass
    assert all(len(l.calls) == 1 for l in locs[:6]) and any("horizon" in l.calls[0] for l in locs[:6])
    assert "first quick pass" in locs[6].calls[0] and final.extra["refined"] == 1
    assert final.usage.calls == 5 + 6 + 1


def test_fast_side_never_waits_for_a_second_look(tmp_path, features, monkeypatch):
    final, eyes, locs, an = run_with(tmp_path, features, monkeypatch, 5, 5)
    assert an.refiner is None and an.plan.parallel and final.usage.calls == 5 + 6


def test_votes_merge(tmp_path, features, monkeypatch):
    warsaw = {"is_street_view": True, "checklist": {**CHECKED, "bollards": "red top"},
              "candidates": [{"country": "Poland", "lat": 52.23, "lon": 21.01, "place": "Warsaw", "probability": 0.5}],
              "clues": [{"clue": "sign", "points_to": "Poland"}]}
    near_krakow = {"is_street_view": True, "checklist": CHECKED,
                   "candidates": [{"country": "Poland", "lat": 50.1, "lon": 20.0, "place": "near Krakow",
                                   "probability": 0.6}], "clues": []}
    final, _, locs, an = run_with(tmp_path, features, monkeypatch, 5, 2, [KRAKOW, warsaw])
    assert an.plan.votes == 2 and all(len(l.calls) == 1 for l in locs)
    final, _, locs, an = run_with(tmp_path, features, monkeypatch, 5, 4, [KRAKOW, warsaw, near_krakow, near_krakow])
    assert final.places[0]["place"] == "Krakow" and final.places[0]["votes"] == 3   # 3 of 4 looks
    assert final.places[0]["probability"] == pytest.approx((0.7 + 0.6 + 0.6) / 4)
    assert final.clues and final.checklist["bollards"] == "red top"   # what only one look saw is kept


def test_meta_only(tmp_path, features, monkeypatch):
    weak = seen(features=[{"id": "bollards.red_rect", "certainty": "low"}], guess="Japan")
    final, eyes, locs, an = run_with(tmp_path, features, monkeypatch, 5, 1, eyes_answer=weak, meta_only=True)
    assert not locs and an.refiner is None                         # the sliders do not apply
    # ONE catalog request with all five parts as images: the catalog is sent once
    assert len(eyes) == 1 and len(eyes[0].calls) == 1 and len(eyes[0].images[0]) == 5
    assert "5 images are ONE screenshot" in eyes[0].calls[0] and "far distance" in eyes[0].calls[0]
    assert final.country == "Poland" and final.meta_only           # the AI's guess (Japan) is left out
    assert final.places == [] and final.metas and final.usage.calls == 1
    assert "meta only" in an.label


def test_sun_with_a_compass(features):
    shared = [{"id": "poles.shared", "certainty": "high"}]
    north = scoring.score(seen(features=shared), features)
    south = scoring.score(seen(features=shared, sun="north"), features)   # sun in the north
    assert any(e.text.startswith("sun to the north") for e in south.evidence)
    from geometa_overlay.countries import SOUTHERN
    assert south.country in SOUTHERN or dict(south.top).get(north.country, 0) < north.confidence


def test_merge_seen():
    a = seen(driving_side="unknown", scripts=["latin"], features=[{"id": "x", "certainty": "low"}])
    b = seen(driving_side="left", scripts=["hangul"], sun="south",
             features=[{"id": "x", "certainty": "high"}, {"id": "y", "certainty": "low"}])
    m = analyzer.merge_seen([a, b])
    assert m["driving_side"] == "left" and m["scripts"] == ["hangul", "latin"] and m["sun"] == "south"
    assert {f["id"]: f["certainty"] for f in m["features"]} == {"x": "high", "y": "low"}


def test_no_street_view(tmp_path, features, monkeypatch, settings):
    from PIL import Image
    made = iter([FakeProvider(seen(is_street_view=False)), FakeProvider({}), FakeProvider({}), FakeProvider({})])
    monkeypatch.setattr(analyzer, "make_provider", lambda *a, **k: next(made))
    assert asyncio.run(Analyzer(settings, features=features).run(Image.new("RGB", (8, 8)))) is None
