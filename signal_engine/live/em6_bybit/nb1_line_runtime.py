"""Параллельные линии с логикой NB1 (nb1, nb3): состояние watch и префиксы ордеров."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

Nb1LineId = Literal["nb1", "nb3"]

ORDER_PREFIX: dict[Nb1LineId, str] = {"nb1": "e6b", "nb3": "e6b3"}


@dataclass
class Nb1LineWatchBundle:
    watch: dict[str, Any]
    triple: dict[str, Any]
    quad: dict[str, Any]
    last_universe: dict[str, Any]
    last_triple: dict[str, Any]
    last_quad: dict[str, Any]
    acted_signal_bar: dict[str, int]


def nb1_line_bundle(strategy: Any, line: Nb1LineId) -> Nb1LineWatchBundle:
    if line == "nb3":
        return Nb1LineWatchBundle(
            watch=strategy._watch_nb3,
            triple=strategy._triple_stoch_watch_nb3,
            quad=strategy._quad_stoch_watch_nb3,
            last_universe=strategy._last_universe_watch_nb3,
            last_triple=strategy._last_triple_stoch_watch_nb3,
            last_quad=strategy._last_quad_stoch_watch_nb3,
            acted_signal_bar=strategy._acted_signal_bar_nb3,
        )
    return Nb1LineWatchBundle(
        watch=strategy._watch,
        triple=strategy._triple_stoch_watch,
        quad=strategy._quad_stoch_watch,
        last_universe=strategy._last_universe_watch,
        last_triple=strategy._last_triple_stoch_watch,
        last_quad=strategy._last_quad_stoch_watch,
        acted_signal_bar=strategy._acted_signal_bar,
    )


def assign_watch_bundle(
    strategy: Any, line: Nb1LineId, bundle: Nb1LineWatchBundle
) -> None:
    if line == "nb3":
        strategy._watch_nb3 = bundle.watch
        strategy._triple_stoch_watch_nb3 = bundle.triple
        strategy._quad_stoch_watch_nb3 = bundle.quad
        strategy._last_universe_watch_nb3 = bundle.last_universe
        strategy._last_triple_stoch_watch_nb3 = bundle.last_triple
        strategy._last_quad_stoch_watch_nb3 = bundle.last_quad
        strategy._acted_signal_bar_nb3 = bundle.acted_signal_bar
    else:
        strategy._watch = bundle.watch
        strategy._triple_stoch_watch = bundle.triple
        strategy._quad_stoch_watch = bundle.quad
        strategy._last_universe_watch = bundle.last_universe
        strategy._last_triple_stoch_watch = bundle.last_triple
        strategy._last_quad_stoch_watch = bundle.last_quad
        strategy._acted_signal_bar = bundle.acted_signal_bar