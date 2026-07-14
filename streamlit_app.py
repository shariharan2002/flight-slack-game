from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List, Literal

import numpy as np
import pandas as pd
import streamlit as st

from flight_timeline_component import flight_timeline


st.set_page_config(
    page_title="Flight Slack Game",
    page_icon="✈️",
    layout="wide",
)

FLIGHT_NAMES = [f"F{i}" for i in range(1, 7)]
DURATION_MIN = 60
BASE_CLOCK = datetime(2026, 1, 1, 8, 0)
DEFAULT_TOTAL_SLACK = 250
MAX_TOTAL_SLACK = 600
SNAP_MIN = 5
DEFAULT_STARTS = {
    "F1": 0,
    "F2": 110,
    "F3": 220,
    "F4": 330,
    "F5": 440,
    "F6": 550,
}
LOCKED_FLIGHTS = ["F1", "F6"]
TIMELINE_MIN = 0


def build_even_schedule(total_slack: int) -> Dict[str, int]:
    total_slack = int(total_slack)
    if total_slack < 0 or total_slack % SNAP_MIN != 0:
        raise ValueError("Total slack must be a nonnegative multiple of 5 minutes.")

    connection_count = len(FLIGHT_NAMES) - 1
    slack_units = total_slack // SNAP_MIN
    base_units, extra_units = divmod(slack_units, connection_count)
    connection_slacks = [
        (base_units + (1 if index < extra_units else 0)) * SNAP_MIN
        for index in range(connection_count)
    ]

    starts = {"F1": 0}
    for index in range(1, len(FLIGHT_NAMES)):
        previous = FLIGHT_NAMES[index - 1]
        current = FLIGHT_NAMES[index]
        starts[current] = (
            starts[previous] + DURATION_MIN + connection_slacks[index - 1]
        )
    return starts


def fixed_final_departure(total_slack: int) -> int:
    return (len(FLIGHT_NAMES) - 1) * DURATION_MIN + int(total_slack)


def init_state() -> None:
    defaults = {
        "departure_times": DEFAULT_STARTS.copy(),
        "primary_delays": None,
        "simulation_started": False,
        "timeline_version": 0,
        "allocation_kind": None,
        "allocation_summary": None,
        "distribution_description": None,
        "total_slack_budget": DEFAULT_TOTAL_SLACK,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def clock_text(minutes_from_base: float) -> str:
    value = BASE_CLOCK + timedelta(minutes=float(minutes_from_base))
    return value.strftime("%H:%M")


def delay_color(delay: float, red_at: float = 90.0) -> str:
    ratio = min(max(float(delay) / red_at, 0.0), 1.0)
    hue = round(120 * (1.0 - ratio))
    lightness = 42 if ratio > 0.45 else 38
    return f"hsl({hue}, 78%, {lightness}%)"


def total_score_color(total_delay: float) -> str:
    average_delay = total_delay / len(FLIGHT_NAMES)
    return delay_color(average_delay, red_at=60.0)


def sanitize_schedule(
    raw: Dict[str, float],
    total_slack: int,
) -> Dict[str, int]:
    fixed_schedule = build_even_schedule(total_slack)
    starts = fixed_schedule.copy()
    for name in FLIGHT_NAMES:
        if name in raw:
            starts[name] = int(round(float(raw[name]) / SNAP_MIN) * SNAP_MIN)

    starts["F1"] = fixed_schedule["F1"]
    starts["F6"] = fixed_schedule["F6"]

    for i in range(1, len(FLIGHT_NAMES) - 1):
        name = FLIGHT_NAMES[i]
        previous_name = FLIGHT_NAMES[i - 1]
        next_name = FLIGHT_NAMES[i + 1]
        lower = starts[previous_name] + DURATION_MIN
        upper = starts[next_name] - DURATION_MIN
        starts[name] = max(lower, min(starts[name], upper))

    for i in range(len(FLIGHT_NAMES) - 2, 0, -1):
        name = FLIGHT_NAMES[i]
        previous_name = FLIGHT_NAMES[i - 1]
        next_name = FLIGHT_NAMES[i + 1]
        lower = starts[previous_name] + DURATION_MIN
        upper = starts[next_name] - DURATION_MIN
        starts[name] = max(lower, min(starts[name], upper))

    return starts


def calculate_slacks(starts: Dict[str, int]) -> Dict[str, int]:
    slacks = {"F1": 0}
    for i in range(1, len(FLIGHT_NAMES)):
        current = FLIGHT_NAMES[i]
        previous = FLIGHT_NAMES[i - 1]
        previous_arrival = starts[previous] + DURATION_MIN
        slacks[current] = max(0, starts[current] - previous_arrival)
    return slacks


def simulate(starts: Dict[str, int], primary_delays: List[int]) -> pd.DataFrame:
    slacks = calculate_slacks(starts)
    rows = []
    previous_delay = 0

    for index, name in enumerate(FLIGHT_NAMES):
        primary = int(primary_delays[index])
        slack = int(slacks[name])
        propagated_delay = max(0, previous_delay + primary - slack)
        scheduled_departure = starts[name]
        scheduled_arrival = scheduled_departure + DURATION_MIN
        actual_departure = scheduled_departure + propagated_delay
        actual_arrival = scheduled_arrival + propagated_delay

        rows.append(
            {
                "Flight": name,
                "SDT": clock_text(scheduled_departure),
                "SAT": clock_text(scheduled_arrival),
                "Slack before (min)": slack,
                "Primary delay (min)": primary,
                "Arrival delay (min)": propagated_delay,
                "ADT": clock_text(actual_departure),
                "AAT": clock_text(actual_arrival),
            }
        )
        previous_delay = propagated_delay

    return pd.DataFrame(rows)


def find_extreme_slack_allocation(
    primary_delays: List[int],
    objective: Literal["minimum", "maximum"],
    total_slack: int,
) -> tuple[Dict[str, int], Dict[str, int], int]:
    connection_count = len(FLIGHT_NAMES) - 1
    total_slack = int(total_slack)
    equal_slack = total_slack / connection_count
    first_delay = max(0, int(primary_delays[0]))

    states = {
        (0, first_delay): (
            first_delay,
            first_delay,
            0.0,
            tuple(),
        )
    }

    for flight_index in range(1, len(FLIGHT_NAMES)):
        next_states = {}
        primary = int(primary_delays[flight_index])

        for (used_slack, previous_delay), record in states.items():
            tad_so_far, maximum_delay, imbalance, path = record
            remaining_slack = total_slack - used_slack

            for slack in range(0, remaining_slack + 1, SNAP_MIN):
                new_used_slack = used_slack + slack
                new_delay = max(0, previous_delay + primary - slack)
                candidate = (
                    tad_so_far + new_delay,
                    max(maximum_delay, new_delay),
                    imbalance + (slack - equal_slack) ** 2,
                    path + (slack,),
                )
                state_key = (new_used_slack, new_delay)
                incumbent = next_states.get(state_key)

                if incumbent is None:
                    next_states[state_key] = candidate
                elif objective == "minimum" and candidate[:3] < incumbent[:3]:
                    next_states[state_key] = candidate
                elif objective == "maximum" and candidate[:3] > incumbent[:3]:
                    next_states[state_key] = candidate

        states = next_states

    final_candidates = [
        record
        for (used_slack, _), record in states.items()
        if used_slack == total_slack
    ]

    if objective == "minimum":
        selected = min(final_candidates, key=lambda record: record[:3])
    else:
        selected = max(final_candidates, key=lambda record: record[:3])

    extreme_tad, _, _, extreme_path = selected
    extreme_slacks = {"F1": 0}
    for index, slack in enumerate(extreme_path, start=2):
        extreme_slacks[f"F{index}"] = int(slack)

    extreme_starts = {"F1": 0}
    for index in range(1, len(FLIGHT_NAMES)):
        previous = FLIGHT_NAMES[index - 1]
        current = FLIGHT_NAMES[index]
        extreme_starts[current] = (
            extreme_starts[previous]
            + DURATION_MIN
            + extreme_slacks[current]
        )

    if extreme_starts["F6"] != fixed_final_departure(total_slack):
        raise RuntimeError("Extreme schedule does not preserve the selected slack budget.")

    return extreme_starts, extreme_slacks, int(extreme_tad)


def sample_primary_delays(
    distribution: str,
    rng: np.random.Generator,
    normal_mean: float,
    normal_std: float,
    uniform_min: float,
    uniform_max: float,
) -> tuple[List[int], str]:
    if distribution == "Normal":
        sampled = rng.normal(normal_mean, normal_std, len(FLIGHT_NAMES))
        description = f"Normal(μ={normal_mean:g}, σ={normal_std:g}), clipped at 0"
    else:
        sampled = rng.uniform(uniform_min, uniform_max, len(FLIGHT_NAMES))
        description = f"Uniform({uniform_min:g}, {uniform_max:g})"

    delays = np.rint(np.maximum(sampled, 0)).astype(int).tolist()
    return delays, description


def build_component_flights(
    starts: Dict[str, int],
    results: pd.DataFrame | None,
) -> List[dict]:
    result_lookup = {}
    if results is not None:
        result_lookup = results.set_index("Flight").to_dict(orient="index")

    flights = []
    for name in FLIGHT_NAMES:
        delay = None
        if name in result_lookup:
            delay = int(result_lookup[name]["Arrival delay (min)"])

        flights.append(
            {
                "id": name,
                "label": name,
                "start": starts[name],
                "duration": DURATION_MIN,
                "draggable": name not in LOCKED_FLIGHTS,
                "delay": delay,
            }
        )
    return flights


def handle_slack_budget_change() -> None:
    selected_slack_budget = int(st.session_state.slack_budget_input)
    if selected_slack_budget == st.session_state.total_slack_budget:
        return

    st.session_state.total_slack_budget = selected_slack_budget
    st.session_state.departure_times = build_even_schedule(selected_slack_budget)
    st.session_state.primary_delays = None
    st.session_state.simulation_started = False
    st.session_state.allocation_kind = None
    st.session_state.allocation_summary = None
    st.session_state.distribution_description = None
    st.session_state.timeline_version += 1


def reset_game() -> None:
    st.session_state.departure_times = build_even_schedule(
        st.session_state.total_slack_budget
    )
    st.session_state.primary_delays = None
    st.session_state.simulation_started = False
    st.session_state.allocation_kind = None
    st.session_state.allocation_summary = None
    st.session_state.distribution_description = None
    st.session_state.timeline_version += 1


def apply_extreme_allocation(kind: Literal["optimal", "worst"]) -> None:
    before_results = simulate(
        st.session_state.departure_times,
        st.session_state.primary_delays,
    )
    before_tad = int(before_results["Arrival delay (min)"].sum())
    objective = "minimum" if kind == "optimal" else "maximum"
    starts, slacks, target_tad = find_extreme_slack_allocation(
        st.session_state.primary_delays,
        objective,
        st.session_state.total_slack_budget,
    )
    st.session_state.departure_times = starts
    st.session_state.allocation_kind = kind
    st.session_state.allocation_summary = {
        "kind": kind,
        "before_tad": before_tad,
        "target_tad": target_tad,
        "change": target_tad - before_tad,
        "slacks": slacks,
    }
    st.session_state.timeline_version += 1


init_state()

st.markdown(
    """
    <style>
        .block-container {
            max-width: 1250px;
            padding-top: 5rem;
            padding-bottom: 2rem;
        }
        .hero-title {
            font-size: 2.35rem;
            font-weight: 800;
            letter-spacing: -0.04em;
            margin-bottom: 0.15rem;
        }
        .hero-subtitle {
            color: #64748b;
            font-size: 1.02rem;
            margin-bottom: 1rem;
        }
        .score-card {
            border-radius: 18px;
            padding: 1.25rem 1.4rem;
            color: white;
            box-shadow: 0 10px 24px rgba(15, 23, 42, 0.14);
            min-height: 126px;
        }
        .score-label {
            font-size: 0.82rem;
            font-weight: 700;
            opacity: 0.9;
            text-transform: uppercase;
            letter-spacing: 0.08em;
        }
        .score-value {
            font-size: 2.35rem;
            line-height: 1.1;
            font-weight: 850;
            margin-top: 0.35rem;
        }
        .score-note {
            margin-top: 0.25rem;
            opacity: 0.92;
            font-size: 0.9rem;
        }
        .neutral-card {
            border: 1px solid #dbe3ec;
            border-radius: 18px;
            padding: 1.25rem 1.4rem;
            background: #f8fafc;
            min-height: 126px;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

with st.sidebar:
    st.header("Schedule constraint")
    selected_slack_budget = st.number_input(
        "Total slack budget (minutes)",
        min_value=0,
        max_value=MAX_TOTAL_SLACK,
        value=DEFAULT_TOTAL_SLACK,
        step=SNAP_MIN,
        key="slack_budget_input",
        on_change=handle_slack_budget_change,
        help=(
            "This is the total scheduled idle time distributed across the five "
            "connections. Changing it resets the current simulation."
        ),
    )
    st.caption(
        "F1 stays at 08:00. F6 is fixed from the chosen budget: "
        "F6 SDT = 08:00 + 5 flight-hours + total slack."
    )

    st.divider()
    st.header("Delay scenario")
    distribution = st.selectbox(
        "Distribution",
        options=["Normal", "Uniform"],
        index=0,
    )

    normal_mean = 20.0
    normal_std = 10.0
    uniform_min = 0.0
    uniform_max = 40.0

    if distribution == "Normal":
        normal_mean = st.number_input(
            "Mean, μ (minutes)",
            min_value=0.0,
            max_value=180.0,
            value=20.0,
            step=1.0,
        )
        normal_std = st.number_input(
            "Standard deviation, σ",
            min_value=0.0,
            max_value=120.0,
            value=10.0,
            step=1.0,
        )
    else:
        uniform_min = st.number_input(
            "Minimum delay (minutes)",
            min_value=0.0,
            max_value=180.0,
            value=0.0,
            step=1.0,
        )
        uniform_max = st.number_input(
            "Maximum delay (minutes)",
            min_value=float(uniform_min),
            max_value=240.0,
            value=max(40.0, float(uniform_min)),
            step=1.0,
        )

    use_seed = st.checkbox("Use a fixed random seed", value=False)
    seed = st.number_input(
        "Random seed",
        min_value=0,
        max_value=1_000_000,
        value=42,
        step=1,
        disabled=not use_seed,
    )

    run_clicked = st.button(
        "Run simulation",
        type="primary",
        width="stretch",
    )
    optimal_clicked = st.button(
        "✨ Optimal Slack Allocation",
        width="stretch",
        disabled=not st.session_state.simulation_started,
        help="Globally minimize TAD for the current sampled scenario.",
    )
    worst_clicked = st.button(
        "⚠️ Worst Slack Allocation",
        width="stretch",
        disabled=not st.session_state.simulation_started,
        help="Globally maximize TAD for the current sampled scenario.",
    )
    reset_clicked = st.button(
        "Reset game",
        width="stretch",
    )

    if distribution == "Normal":
        st.caption(
            "Normal samples are independent, rounded to whole minutes, and clipped at 0."
        )
    else:
        st.caption(
            "Uniform samples are independent and rounded to whole minutes."
        )

if reset_clicked:
    reset_game()
    st.rerun()

if run_clicked:
    rng = np.random.default_rng(int(seed) if use_seed else None)
    delays, description = sample_primary_delays(
        distribution=distribution,
        rng=rng,
        normal_mean=normal_mean,
        normal_std=normal_std,
        uniform_min=uniform_min,
        uniform_max=uniform_max,
    )
    st.session_state.primary_delays = delays
    st.session_state.distribution_description = description
    st.session_state.simulation_started = True
    st.session_state.allocation_kind = None
    st.session_state.allocation_summary = None
    st.rerun()

if optimal_clicked and st.session_state.simulation_started:
    apply_extreme_allocation("optimal")
    st.rerun()

if worst_clicked and st.session_state.simulation_started:
    apply_extreme_allocation("worst")
    st.rerun()

starts = st.session_state.departure_times.copy()
results = None
if st.session_state.simulation_started:
    results = simulate(starts, st.session_state.primary_delays)

st.markdown(
    '<div class="hero-title">✈️ Flight Slack Game</div>',
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="hero-subtitle">'
    "Choose the total slack budget, then drag F2–F5 to redistribute it. "
    "F1 is fixed, and F6 is fixed by the selected budget."
    "</div>",
    unsafe_allow_html=True,
)

summary = st.session_state.allocation_summary
if summary is not None:
    if summary["kind"] == "optimal":
        improvement = summary["before_tad"] - summary["target_tad"]
        if improvement > 0:
            st.success(
                "Optimal allocation applied: "
                f"TAD improved from {summary['before_tad']} to "
                f"{summary['target_tad']} minutes "
                f"(−{improvement} minutes)."
            )
        else:
            st.success(
                "The current allocation was already TAD-optimal. "
                f"Minimum TAD: {summary['target_tad']} minutes."
            )
    else:
        deterioration = summary["target_tad"] - summary["before_tad"]
        if deterioration > 0:
            st.warning(
                "Worst allocation applied: "
                f"TAD increased from {summary['before_tad']} to "
                f"{summary['target_tad']} minutes "
                f"(+{deterioration} minutes)."
            )
        else:
            st.warning(
                "The current allocation was already TAD-worst. "
                f"Maximum TAD: {summary['target_tad']} minutes."
            )

if results is None:
    score_col, info_col = st.columns([1.15, 1])
    with score_col:
        neutral_score_html = """
        <div class="neutral-card">
            <div class="score-label" style="color:#475569;">Total arrival delay</div>
            <div class="score-value" style="color:#0f172a;">—</div>
            <div class="score-note" style="color:#64748b;">
                Click <b>Run simulation</b> to sample primary delays and activate colors.
            </div>
        </div>
        """
        st.markdown(neutral_score_html, unsafe_allow_html=True)
    with info_col:
        slacks = calculate_slacks(starts)
        total_slack = sum(slacks.values())
        slack_html = f"""
        <div class="neutral-card">
            <div class="score-label" style="color:#475569;">Available connection slack</div>
            <div class="score-value" style="color:#0f172a;">{total_slack} min</div>
            <div class="score-note" style="color:#64748b;">
                Selected simulation constraint; dragging changes only where it is placed.
            </div>
        </div>
        """
        st.markdown(slack_html, unsafe_allow_html=True)
else:
    total_delay = int(results["Arrival delay (min)"].sum())
    average_delay = float(results["Arrival delay (min)"].mean())
    otp15 = float((results["Arrival delay (min)"] <= 15).mean() * 100)
    score_color = total_score_color(total_delay)

    allocation_note = ""
    if st.session_state.allocation_kind == "optimal":
        allocation_note = " · Minimum on the 5-minute grid"
    elif st.session_state.allocation_kind == "worst":
        allocation_note = " · Maximum on the 5-minute grid"

    score_html = f"""
    <div class="score-card" style="background:{score_color};">
        <div class="score-label">Total arrival delay</div>
        <div class="score-value">{total_delay} min</div>
        <div class="score-note">Σ(AAT − SAT) across all six flights{allocation_note}</div>
    </div>
    """

    score_col, avg_col, otp_col = st.columns([1.25, 0.85, 0.85])
    with score_col:
        st.markdown(score_html, unsafe_allow_html=True)
    with avg_col:
        st.metric("Average arrival delay", f"{average_delay:.1f} min")
    with otp_col:
        st.metric("OTP15", f"{otp15:.0f}%")
        st.caption("Share of flights arriving no more than 15 minutes late.")

flight_colors = {}
for name in FLIGHT_NAMES:
    if results is None:
        flight_colors[name] = "#64748b"
    else:
        delay = int(
            results.loc[results["Flight"] == name, "Arrival delay (min)"].iloc[0]
        )
        flight_colors[name] = delay_color(delay)

component_flights = build_component_flights(starts, results)
returned_positions = flight_timeline(
    flights=component_flights,
    positions=starts,
    colors=flight_colors,
    min_time=TIMELINE_MIN,
    max_time=starts["F6"] + DURATION_MIN,
    step=SNAP_MIN,
    base_clock=BASE_CLOCK.strftime("%H:%M"),
    key=f"flight-timeline-{st.session_state.timeline_version}",
)

if returned_positions:
    cleaned = sanitize_schedule(
        returned_positions,
        st.session_state.total_slack_budget,
    )
    if cleaned != st.session_state.departure_times:
        st.session_state.departure_times = cleaned
        st.session_state.allocation_kind = None
        st.session_state.allocation_summary = None
        st.rerun()

st.caption(
    f"Total slack budget: {st.session_state.total_slack_budget} minutes. "
    "Drag the middle flight blocks; times snap to 5-minute increments, "
    "flight order is preserved, and the selected budget cannot change."
)

with st.expander("Model equations and interpretation", expanded=False):
    st.markdown(
        r"""
        For flight \(i\), define the scheduled connection slack from the preceding
        flight as

        \[
        s_i = \max(0,\; SDT_i - SAT_{i-1}).
        \]

        The simulated delay propagation used in the game is

        \[
        \delta_1 = \max(0,\; p_1),
        \qquad
        \delta_i = \max(0,\; \delta_{i-1} + p_i - s_i), \quad i=2,\ldots,6.
        \]

        Then

        \[
        ADT_i = SDT_i + \delta_i,
        \qquad
        AAT_i = SAT_i + \delta_i.
        \]

        The game score is total arrival delay:

        \[
        \text{TAD} = \sum_{i=1}^{6}(AAT_i-SAT_i)
                   = \sum_{i=1}^{6}\delta_i.
        \]

        The chosen total slack budget is enforced as

        \[
        \sum_{i=2}^{6} s_i = B,
        \]

        where \(B\) is selected before running the simulation. F1 remains fixed
        at 08:00, and the resulting F6 scheduled departure is

        \[
        SDT_6 = 08{:}00 + 5(60) + B.
        \]

        **Optimal Slack Allocation** exactly minimizes TAD, while
        **Worst Slack Allocation** exactly maximizes TAD, subject to that selected
        budget and 5-minute slack increments. For equal TAD values, the optimizer
        uses maximum flight delay and allocation imbalance as deterministic
        tie-breakers.
        """
    )
    st.info(
        "The sum of arrival delays is a delay score. Airline on-time performance "
        "is normally reported as a percentage, so the app separately shows OTP15."
    )

if results is not None:
    st.subheader("Simulation details")
    display_results = results.copy()
    st.dataframe(
        display_results,
        hide_index=True,
        width="stretch",
        column_config={
            "Primary delay (min)": st.column_config.NumberColumn(format="%d"),
            "Arrival delay (min)": st.column_config.ProgressColumn(
                min_value=0,
                max_value=max(
                    60,
                    int(display_results["Arrival delay (min)"].max()),
                ),
                format="%d min",
            ),
        },
    )

    st.subheader("Primary delay scenario")
    if st.session_state.distribution_description:
        st.caption(st.session_state.distribution_description)
    scenario_cols = st.columns(6)
    for i, name in enumerate(FLIGHT_NAMES):
        primary = st.session_state.primary_delays[i]
        with scenario_cols[i]:
            st.metric(name, f"{primary} min")
else:
    st.subheader("Current scheduled connections")
    slacks = calculate_slacks(starts)
    schedule_rows = []
    for name in FLIGHT_NAMES:
        schedule_rows.append(
            {
                "Flight": name,
                "SDT": clock_text(starts[name]),
                "SAT": clock_text(starts[name] + DURATION_MIN),
                "Slack before (min)": slacks[name],
                "Movable": "No" if name in LOCKED_FLIGHTS else "Yes",
            }
        )
    st.dataframe(pd.DataFrame(schedule_rows), hide_index=True, width="stretch")
