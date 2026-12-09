"""Exclude stable / fiat-pegged linear USDT pairs from research universe."""
from __future__ import annotations

STABLE_BASES = frozenset(
    {
        "USDC",
        "USDT",
        "DAI",
        "TUSD",
        "USDD",
        "USDE",
        "FDUSD",
        "BUSD",
        "USD1",
        "EURC",
        "PYUSD",
        "USDP",
        "FRAX",
        "LUSD",
        "SUSD",
        "GUSD",
        "USTC",
        "UST",
        "USDY",
        "USD0",
        "USDL",
        "DEUSD",
        "CRVUSD",
        "EURI",
        "AEUR",
        "EURT",
        "XAUT",
        "PAXG",
    }
)

STABLE_SYMBOL_BLOCKLIST = frozenset(
    {
        "USDCUSDT",
        "USDTUSDT",
        "DAIUSDT",
        "TUSDUSDT",
        "USDEUSDT",
        "FDUSDUSDT",
        "BUSDUSDT",
        "USD1USDT",
    }
)


def is_excluded_symbol(symbol: str) -> bool:
    sym = str(symbol or "").strip().upper()
    if not sym.endswith("USDT"):
        return True
    if sym in STABLE_SYMBOL_BLOCKLIST:
        return True
    base = sym[: -len("USDT")]
    if not base:
        return True
    return base in STABLE_BASES


def filter_symbols(symbols: list[str], *, limit: int) -> list[str]:
    out: list[str] = []
    for s in symbols:
        if is_excluded_symbol(s):
            continue
        out.append(s)
        if len(out) >= limit:
            break
    return out