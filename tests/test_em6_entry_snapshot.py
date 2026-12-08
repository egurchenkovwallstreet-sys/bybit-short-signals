from signal_engine.live.em6_bybit.entry_snapshot import (
    flatten_entry_filters,
    has_nb1_entry_snapshot,
)


def test_has_snapshot_nested_filters():
    ej = {
        "signal_bar_ts": 1000,
        "nw_entry_filters": {"stoch_d": 45.0, "flat_range_pct": 5.0},
    }
    flat = flatten_entry_filters(ej)
    assert flat["stoch_d"] == 45.0
    assert has_nb1_entry_snapshot(ej)


def test_missing_signal_bar():
    assert not has_nb1_entry_snapshot({"stoch_d": 50.0})


def test_audit_only_ok():
    assert has_nb1_entry_snapshot(
        {"signal_bar_ts": 1, "nb1_entry_audit": {"flat_range_pct": 4.0}}
    )