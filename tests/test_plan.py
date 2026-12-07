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
    cheap = make_plan(5, 1)
    assert cheap.tier == "fast" and not cheap.eyes and cheap.votes == 1 and cheap.brief and cheap.image_side == 768
    fast_accurate = make_plan(5, 5)
    assert fast_accurate.parallel and fast_accurate.votes == 6 and not fast_accurate.second_looks
    slow_accurate = make_plan(1, 5)
    assert slow_accurate.tier == "strong" and slow_accurate.effort == "high" and slow_accurate.second_looks == 2
    assert len(slow_accurate.eyes_looks) == 5 and not slow_accurate.parallel
    default = make_plan(3, 3)
    assert default.tier == "base" and default.eyes and default.votes == 2 and default.second_looks == 1
    meta = make_plan(1, 5, meta_only=True)
    assert meta.meta_only and not meta.looks and not meta.second_looks
    assert make_plan(1, 5, True).eyes_looks == make_plan(5, 1, True).eyes_looks   # sliders do not apply
    assert make_plan(4, 1).second_looks == 1 and make_plan(1, 1).second_looks == 3   # no catalog: more looks


def test_every_step_changes_the_plan():
    """Neighbouring slider positions never do the same thing."""
    for s in SCALE:
        for a in SCALE:
            if a < 5:
                assert make_plan(s, a).summary != make_plan(s, a + 1).summary, (s, a)
            if s < 5:
                assert make_plan(s, a).summary != make_plan(s + 1, a).summary, (s, a)


def test_outlook_moves_the_right_way():
    for s in SCALE:
        row = [estimate.outlook(s, a) for a in SCALE]
        assert all(x.accuracy <= y.accuracy for x, y in zip(row, row[1:]))      # more accuracy, never worse
        assert all(x.fills[1] < y.fills[1] for x, y in zip(row, row[1:]))       # and the bar always moves
        assert all(x.total_tokens < y.total_tokens for x, y in zip(row, row[1:]))
    for a in SCALE:
        col = [estimate.outlook(s, a) for s in SCALE]
        assert all(x.time >= y.time for x, y in zip(col, col[1:]))              # more speed, never slower
        assert all(x.secs > y.secs for x, y in zip(col, col[1:]))


def test_steps_are_big():
    """Every accuracy step at least ~1.3x the tokens, every speed step at least ~1.3x the time."""
    for s in SCALE:
        for a in range(1, 5):
            lo, hi = estimate.outlook(s, a), estimate.outlook(s, a + 1)
            assert hi.total_tokens >= 1.3 * lo.total_tokens, (s, a)
    for a in SCALE:
        for s in range(1, 5):
            slow, fast = estimate.outlook(s, a), estimate.outlook(s + 1, a)
            assert slow.secs >= 1.25 * fast.secs, (s, a)
    rough, best = estimate.outlook(5, 1), estimate.outlook(1, 5)
    assert (rough.time, rough.accuracy, rough.tokens) == (1, 1, 1)
    assert (best.time, best.accuracy, best.tokens) == (5, 5, 5)
    assert best.total_tokens > 20 * rough.total_tokens and best.secs > 5 * rough.secs
    assert "accuracy: " in estimate.line(rough)


def test_eval_summary():
    from geometa_overlay.evaluate import summarize
    rows = [{"top1": True, "secs": 3.0, "usage": {"input_tokens": 10, "output_tokens": 300, "cache_read_tokens": 30000,
                                                  "cache_write_tokens": 2000, "cost_usd": None, "calls": 2}, "km": 40.0},
            {"top1": False, "secs": 5.0, "usage": {"input_tokens": 10, "output_tokens": 300, "cache_read_tokens": 30000,
                                                   "cache_write_tokens": 2000, "cost_usd": None, "calls": 2}}]
    out = summarize(rows)
    assert out["top1"] == 0.5 and out["secs_median"] == 4.0 and out["km_median"] == 40.0
    assert out["new_tokens"] == 2310 and out["tokens"] == 32310
