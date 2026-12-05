from signal_engine.live.em6_bybit.trade_audit import (
    build_entry_reason,
    enrich_trade_row,
    format_exit_reason,
    strategy_line_for_row,
)


def test_nb1_entry_reason():
    ej = {
        "arrow": "up",
        "nw_entry_filters": {"stoch_d": 22.5, "htf_ok": True},
    }
    s = build_entry_reason(entry_json=ej, strategy_line="nb1", side="long")
    assert "NB1" in s
    assert "22.5" in s
    assert "4H" in s


def test_nb2_entry_reason():
    snap = {"entry_arrow_interval": "5"}
    ej = {
        "arrow": "down",
        "nw_entry_filters": {"stoch_d": 88, "nb2_tier": 4},
    }
    s = build_entry_reason(
        entry_json=ej, entry_snapshot=snap, strategy_line="nb2", side="short"
    )
    assert "NB2" in s
    assert "5m" in s
    assert "4TF" in s


def test_enrich_trade_row():
    row = enrich_trade_row(
        {
            "symbol": "BTCUSDT",
            "side": "long",
            "entry_order_id": "e6b-BTC-1",
            "entry_price": 100.0,
            "mark_price": 101.0,
            "unrealised_pnl": 1.5,
            "exit_reason": "trailing_stop_await_exchange",
            "opened_at": 1_700_000_000_000,
            "entry_json": {"arrow": "up", "entry_fill_ms": 1_700_000_000_100},
        }
    )
    assert row["strategy_line"] == "nb1"
    assert row["entry_reason"]
    assert row["exit_reason_label"] == "трейл ROE"
    assert row["entry_fill_ms"] == 1_700_000_000_100


def test_strategy_line_nb2_order_id():
    assert (
        strategy_line_for_row({"entry_order_id": "e6b2-X-1"})
        == "nb2"
    )