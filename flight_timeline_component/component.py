from __future__ import annotations

from pathlib import Path
from typing import Dict, List

import streamlit.components.v1 as components


_COMPONENT_DIR = Path(__file__).parent / "frontend"
_component = components.declare_component(
    "flight_timeline_component",
    path=str(_COMPONENT_DIR),
)


def flight_timeline(
    flights: List[dict],
    positions: Dict[str, int],
    colors: Dict[str, str],
    min_time: int,
    max_time: int,
    step: int,
    base_clock: str,
    key: str,
):
    return _component(
        flights=flights,
        positions=positions,
        colors=colors,
        min_time=min_time,
        max_time=max_time,
        step=step,
        base_clock=base_clock,
        default=positions,
        key=key,
    )
