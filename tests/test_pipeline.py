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


@pytest.mark.parametrize("level,speed,locate_calls", [("country", "balanced", 0), ("city", "balanced", 1),
                                                      ("region", "fast", 1)])
def test_analyzer_levels(tmp_path, features, monkeypatch, level, speed, locate_calls):
    from PIL import Image
    img = Image.new("RGB", (64, 48), "gray")
    settings = build_settings(deep_merge(DEFAULTS, {"level": level, "speed": speed}), tmp_path)
    eyes = FakeProvider(seen(features=[{"id": "bollards.red_rect", "certainty": "high"}]))
    loc = FakeProvider({"candidates": [{"country": "Poland", "lat": 50.06, "lon": 19.94, "place": "Krakow",
                                        "probability": 0.7}], "clues": []})
    made = iter([eyes, loc])
    monkeypatch.setattr(analyzer, "make_provider", lambda *a, **k: next(made))
    an = Analyzer(settings, features=features)
    final = asyncio.run(an.run(img))
    assert final.country == "Poland" and final.level == level
    assert len(loc.calls) == locate_calls
    assert final.usage.calls == 1 + locate_calls
    if level != "country" and speed == "balanced":
        assert "Hint" in loc.calls[0]  # sequential: the locator gets the meta hint


def test_no_street_view(tmp_path, features, monkeypatch, settings):
    from PIL import Image
    eyes = FakeProvider(seen(is_street_view=False))
    made = iter([eyes, FakeProvider({})])
    monkeypatch.setattr(analyzer, "make_provider", lambda *a, **k: next(made))
    assert asyncio.run(Analyzer(settings, features=features).run(Image.new("RGB", (8, 8)))) is None
