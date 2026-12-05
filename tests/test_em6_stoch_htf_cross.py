from signal_engine.live.em6_bybit.stoch_htf_cross import (
    classify_kd_cross,
    _cross_summary,
)


def test_classify_kd_cross_up():
    cross, pos = classify_kd_cross(30.0, 35.0, 40.0, 38.0)
    assert cross == "up"
    assert pos == "above"


def test_classify_kd_cross_down():
    cross, pos = classify_kd_cross(70.0, 65.0, 60.0, 62.0)
    assert cross == "down"
    assert pos == "below"


def test_classify_kd_cross_none_above():
    cross, pos = classify_kd_cross(55.0, 50.0, 58.0, 52.0)
    assert cross == "none"
    assert pos == "above"


def test_cross_summary_readable():
    by_tf = {
        "15": {"kd_cross": "up", "k_vs_d": "above"},
        "30": {"kd_cross": "none", "k_vs_d": "below"},
        "60": {"error": "no_klines"},
        "240": {"kd_cross": "down", "k_vs_d": "below"},
    }
    s = _cross_summary(by_tf)
    assert "M15 K↑D" in s
    assert "M30 K<D" in s
    assert "4h K↓D" in s