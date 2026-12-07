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


def test_geo():
    km = haversine_km(52.2297, 21.0122, 52.52, 13.405)  # Warsaw - Berlin
    assert 510 < km < 525
    assert geoguessr_score(0) == 5000
    assert geoguessr_score(5000) < geoguessr_score(100) < 5000


def test_locate_prompt_per_level():
    assert "nearest notable city" in analyzer.locate_prompt("city")
    assert "region (state" in analyzer.locate_prompt("region")


class FakeProvider:
    def __init__(self, answer, usage=None):
        self.answer, self.usage, self.calls = answer, usage or Usage(input_tokens=100, output_tokens=10, calls=1), []
        self.label = "fake"

    def prewarm(self):
        pass

    async def ask(self, b64, text):
        self.calls.append(text)
        return self.answer, self.usage

    async def close(self):
        pass


def run_with(tmp_path, features, monkeypatch, level, speed, accuracy, loc_answers, eyes_answer=None):
    """Runs the analyzer with fake providers; returns (final, eyes, [locate providers...])."""
    from PIL import Image
    img = Image.new("RGB", (64, 48), "gray")
    settings = build_settings(deep_merge(DEFAULTS, {"level": level, "speed": speed, "accuracy": accuracy}), tmp_path)
    eyes = FakeProvider(eyes_answer or seen(features=[{"id": "bollards.red_rect", "certainty": "high"}]))
    locs = [FakeProvider(a) for a in loc_answers]
    made = iter([eyes, *locs])
    monkeypatch.setattr(analyzer, "make_provider", lambda *a, **k: next(made))
    an = Analyzer(settings, features=features)
    return asyncio.run(an.run(img)), eyes, locs, an


KRAKOW = {"candidates": [{"country": "Poland", "lat": 50.06, "lon": 19.94, "place": "Krakow",
                          "probability": 0.7}], "clues": []}
UNSURE = {"candidates": [{"country": "Poland", "lat": 50.06, "lon": 19.94, "place": "Krakow",
                          "probability": 0.2}], "clues": []}


@pytest.mark.parametrize("level,speed,accuracy,locate_calls", [
    ("country", 3, 3, 0), ("city", 3, 3, 1), ("region", 4, 3, 1), ("country", 3, 4, 1)])
def test_analyzer_levels(tmp_path, features, monkeypatch, level, speed, accuracy, locate_calls):
    final, eyes, locs, an = run_with(tmp_path, features, monkeypatch, level, speed, accuracy, [KRAKOW, KRAKOW])
    assert final.country == "Poland" and final.level == level
    assert len(locs[0].calls) == locate_calls
    assert final.usage.calls == 1 + locate_calls
    if locate_calls and speed <= 3:
        assert "Hint" in locs[0].calls[0]  # one after another: the locator gets the meta hint
    if locate_calls and speed >= 4:
        assert "Hint" not in locs[0].calls[0]


def test_second_look_only_when_unsure(tmp_path, features, monkeypatch):
    # speed 3, accuracy 3: one locator + a refiner for frames below 45% confidence
    weak = seen(features=[{"id": "poles.shared", "certainty": "high"}], guess="Poland")  # metas alone unsure
    final, _, (loc, refiner), _ = run_with(tmp_path, features, monkeypatch, "city", 3, 3, [KRAKOW, KRAKOW], weak)
    assert not refiner.calls and not final.extra.get("refined")
    final, _, (loc, refiner), _ = run_with(tmp_path, features, monkeypatch, "city", 3, 3, [UNSURE, KRAKOW], weak)
    assert final.extra["meta_country"] == "Poland"
    assert len(refiner.calls) == 1 and "first quick pass" in refiner.calls[0]
    assert final.extra["refined"] and final.confidence >= 0.7 and final.usage.calls == 3


def test_votes_run_at_once_and_merge(tmp_path, features, monkeypatch):
    warsaw = {"candidates": [{"country": "Poland", "lat": 52.23, "lon": 21.01, "place": "Warsaw",
                              "probability": 0.5}], "clues": [{"clue": "sign", "points_to": "Poland"}]}
    near_krakow = {"candidates": [{"country": "Poland", "lat": 50.1, "lon": 20.0, "place": "near Krakow",
                                   "probability": 0.6}], "clues": []}
    final, _, locs, an = run_with(tmp_path, features, monkeypatch, "city", 5, 5, [KRAKOW, warsaw, near_krakow])
    assert an.plan.votes == 3 and all(len(l.calls) == 1 for l in locs)
    assert final.places[0]["place"] == "Krakow" and final.places[0]["votes"] == 2   # 2 of 3 votes
    assert final.places[0]["probability"] == pytest.approx((0.7 + 0.6) / 3)
    assert final.clues and final.usage.calls == 4


def test_no_street_view(tmp_path, features, monkeypatch, settings):
    from PIL import Image
    eyes = FakeProvider(seen(is_street_view=False))
    made = iter([eyes, FakeProvider({}), FakeProvider({})])
    monkeypatch.setattr(analyzer, "make_provider", lambda *a, **k: next(made))
    assert asyncio.run(Analyzer(settings, features=features).run(Image.new("RGB", (8, 8)))) is None
