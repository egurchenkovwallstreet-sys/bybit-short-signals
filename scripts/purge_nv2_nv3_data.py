"""Удалить журналы и сделки NB2/NB3 с VPS (не трогает em6_bybit_entry_research)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config
from signal_engine.live.em6_bybit.nb2_store import Nb2Store
from signal_engine.live.em6_bybit.nb3_store import Nb3Store
from signal_engine.live.em6_bybit.store import Em6BybitStore


def main() -> None:
    store = Em6BybitStore()
    conn = store.open()
    nb2 = Nb2Store()
    nb3 = Nb3Store()
    try:
        n_nb2 = nb2.purge_all(conn)
        n_nb3 = nb3.purge_all(conn)
        n_e6b2 = conn.execute(
            """
            DELETE FROM em6_bybit_trades
            WHERE COALESCE(entry_order_id,'') LIKE 'e6b2-%'
               OR COALESCE(entry_order_id,'') LIKE 'e6b3-%'
            """
        ).rowcount
        conn.execute(
            """
            DELETE FROM em6_bybit_trade_stats
            WHERE trade_id NOT IN (SELECT id FROM em6_bybit_trades)
            """
        )
        conn.commit()
    finally:
        conn.close()

    print(f"DB: {config.PAPER_SQLITE_PATH}")
    print(f"nb2_trades deleted: {n_nb2}")
    print(f"nb3_trades deleted: {n_nb3}")
    print(f"em6_bybit e6b2/e6b3 rows deleted: {n_e6b2}")
    print("em6_bybit_entry_research: NOT touched")

    try:
        import subprocess

        for pattern in ("*nb2*", "*nb3*"):
            subprocess.run(
                ["redis-cli", "KEYS", pattern],
                capture_output=True,
                text=True,
                check=False,
            )
        # best-effort flush em6 snapshot keys if named
        subprocess.run(
            ["redis-cli", "DEL", "em6_bybit:snapshot"],
            capture_output=True,
            check=False,
        )
        print("redis: em6_bybit:snapshot DEL issued (if redis-cli present)")
    except Exception as e:
        print(f"redis skip: {e}")


if __name__ == "__main__":
    main()