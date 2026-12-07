import pytest

from geometa_overlay import estimate
from geometa_overlay.plan import SCALE, make_plan, scale_value
from geometa_overlay.settings import DEFAULTS, build_settings, deep_merge


def test_scale_values():
    assert scale_value("speed", "eco") == 2 and scale_value("speed", "max") == 5
    assert scale_value("accuracy", "4") == 4
    for bad in (0, 6, "fast", True, 2.5):
        with pytest.raises(ValueError):
            scale_value("accuracy", bad)


def test_corners():
    cheap = make_plan("city", 5, 1)
    assert cheap.locate_tier == "fast" and cheap.votes == 1 and cheap.refine == "never"
    fast_accurate = make_plan("city", 5, 5)
    assert fast_accurate.parallel and fast_accurate.votes == 3 and fast_accurate.refine == "never"
    slow_accurate = make_plan("city", 1, 5)
    assert not slow_accurate.parallel and slow_accurate.votes == 1 and slow_accurate.refine == "always"
    default = make_plan("city", 3, 3)
    assert default.refine == "unsure" and default.locate_tier == "base" and default.image_side == 1568


def test_country_level_locates_only_when_accuracy_matters():
    assert not make_plan("country", 3, 3).locate
    assert make_plan("country", 3, 4).locate


def test_rough_estimates_move_the_right_way():
    for level in ("country", "city"):
        for s in SCALE:
            row = [estimate.rough(make_plan(level, s, a)) for a in SCALE]
            assert all(x.top1 <= y.top1 for x, y in zip(row, row[1:]))      # more accuracy, never worse
        for a in SCALE:
            col = [estimate.rough(make_plan(level, s, a)) for s in SCALE]
            assert all(x.secs >= y.secs for x, y in zip(col, col[1:]))      # more speed, never slower
    # fast and accurate costs more tokens than slow and accurate
    assert estimate.rough(make_plan("city", 5, 5)).new_tokens > estimate.rough(make_plan("city", 1, 5)).new_tokens


def test_estimate_uses_calibration(tmp_path):
    s = build_settings(deep_merge(DEFAULTS, {"speed": 3, "accuracy": 3}), tmp_path)
    assert estimate.estimate(s).source == "rough"
    point = estimate.make_point(s, {"n": 10, "top1": 0.9, "secs_median": 3.0, "tokens": 30000,
                                    "new_tokens": 4000, "km_median": 50.0, "cost_usd": None})
    estimate.save_point(s.data_dir, point)
    e = estimate.estimate(s)
    assert e.source == "measured" and (e.secs, e.top1, e.km) == (3.0, 0.9, 50)
    faster = estimate.estimate(s, speed=5)
    assert faster.source == "calibrated" and faster.secs < 3.0
    assert estimate.estimate(s, level="region").source == "rough"   # nothing measured there
    estimate.save_point(s.data_dir, {**point, "top1": 0.8})         # same position: replaced
    assert len(estimate.load_calibration(s.data_dir)) == 1


def test_eval_summary():
    from geometa_overlay.evaluate import summarize
    rows = [{"top1": True, "secs": 3.0, "usage": {"input_tokens": 10, "output_tokens": 300, "cache_read_tokens": 30000,
                                                  "cache_write_tokens": 2000, "cost_usd": None, "calls": 2}, "km": 40.0},
            {"top1": False, "secs": 5.0, "usage": {"input_tokens": 10, "output_tokens": 300, "cache_read_tokens": 30000,
                                                   "cache_write_tokens": 2000, "cost_usd": None, "calls": 2}}]
    out = summarize(rows)
    assert out["top1"] == 0.5 and out["secs_median"] == 4.0 and out["km_median"] == 40.0
    assert out["new_tokens"] == 2310 and out["tokens"] == 32310
