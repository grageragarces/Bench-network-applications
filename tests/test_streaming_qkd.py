"""Tests for open-loop time-windowed `streaming_qkd`."""

from __future__ import annotations

import importlib.util
import math

import pytest

from qnetbench.apps import catalog_apps
from qnetbench.backends.reference.engine import ApplicationFailure
from qnetbench.harness.runner import run_once
from qnetbench.metrics import compute_report
from qnetbench.tenancy import ExecutionModel, TenantSpec, application_utility, run_tenants
from qnetbench.topology import LinkModel, chain, line2
from qnetbench.trace.events import AppOutcomeEvent


def _alice_payload(events) -> dict[str, object]:
    for ev in events:
        if isinstance(ev, AppOutcomeEvent) and ev.role == "alice":
            return ev.payload
    raise AssertionError("missing alice AppOutcomeEvent")


def test_streaming_qkd_in_catalog_and_ideal_at_perfect_fidelity() -> None:
    assert "streaming_qkd" in catalog_apps()
    topo = line2(link=LinkModel(1e-3, 1.0, 0.0))
    events = run_once("streaming_qkd", seed=0, topology=topo, cfg={"duration_s": 0.2})
    rep = compute_report(events)
    payload = _alice_payload(events)

    assert rep.app_success is True
    assert 0.15 < rep.app_utility < 0.35
    assert payload["qber"] == 0.0
    assert int(payload["rounds"]) > 100
    assert float(payload["key_rate_hz"]) > 0.0
    assert rep.sim_duration >= 0.2


def test_streaming_qkd_collapses_above_qber_threshold() -> None:
    # At F=0.70 Werner, QBER = (1 - F) * 2/3 = 0.20 > 0.11 -> utility must collapse to 0.
    noisy = line2(link=LinkModel(1e-3, 0.70, 0.0))
    rep = compute_report(run_once("streaming_qkd", seed=0, topology=noisy, cfg={"duration_s": 0.2}))
    assert rep.app_success is False
    assert rep.app_utility == 0.0


def test_streaming_qkd_rate_pacing_caps_rounds_within_window() -> None:
    topo = line2(link=LinkModel(1e-3, 1.0, 0.0))
    events = run_once(
        "streaming_qkd",
        seed=0,
        topology=topo,
        cfg={"duration_s": 0.5, "target_rate_hz": 40.0},
    )
    rep = compute_report(events)
    assert rep.app_success is True
    # 0.5 s at 40 Hz -> exactly 20 rounds (0.000, 0.025, ..., 0.475)
    assert rep.n_delivered == 20


def test_streaming_qkd_eliminates_early_finishing_bias_in_multi_tenant_contention() -> None:
    # Two streaming_qkd tenants with identical duration_s stay active across the whole window,
    # even under strict priority/fidelity asymmetry.
    link = LinkModel(1 / 160, 0.99, 0.0)
    run = run_tenants(
        [
            TenantSpec(
                "high_prio",
                "streaming_qkd",
                {"duration_s": 1.5},
                demand_override={"min_fidelity": 0.95},
            ),
            TenantSpec(
                "low_prio",
                "streaming_qkd",
                {"duration_s": 1.5},
                demand_override={"min_fidelity": 0.85},
            ),
        ],
        arbitration="policy:fifo",
        seed=0,
        link=link,
        classical_latency=1e-3,
        model=ExecutionModel(arrivals="closed_loop", aging="none"),
    )
    end_high = run.traces["high_prio"][-1].t
    end_low = run.traces["low_prio"][-1].t
    assert abs(end_high - end_low) < 0.05
    assert application_utility(run.traces["high_prio"]) > 0.1
    assert application_utility(run.traces["low_prio"]) > 0.1

    # Also works cleanly on a multi-hop topology with NetworkServer.
    topo = chain(3, link=link)
    mh = run_tenants(
        [
            TenantSpec("sq", "streaming_qkd", {"duration_s": 0.25}),
            TenantSpec("g", "distributed_gate", {"reps": 8}),
        ],
        arbitration="policy:shortest_path",
        seed=0,
        link=link,
        classical_latency=1e-3,
        model=ExecutionModel(arrivals="closed_loop", aging="none"),
        topology=topo,
        placement={"sq": ("n0", "n2"), "g": ("n0", "n1")},
    )
    assert compute_report(mh.traces["sq"]).n_delivered > 0


def test_streaming_qkd_edge_cases_and_validation() -> None:
    zero_rep = compute_report(run_once("streaming_qkd", seed=0, cfg={"duration_s": 0.0}))
    assert zero_rep.app_success is False
    assert zero_rep.app_utility == 0.0
    assert zero_rep.n_delivered == 0

    # Zero-latency link terminates cleanly via max_rounds cap instead of hanging.
    zero_lat = line2(link=LinkModel(0.0, 1.0, 0.0))
    capped = compute_report(
        run_once(
            "streaming_qkd", seed=0, topology=zero_lat, cfg={"duration_s": 1.0, "max_rounds": 32}
        )
    )
    assert capped.n_delivered == 32
    assert capped.app_success is True

    for bad_cfg in (
        {"duration_s": -0.1},
        {"duration_s": math.nan},
        {"target_rate_hz": 0.0},
        {"target_rate_hz": -10.0},
        {"max_rounds": -1},
    ):
        with pytest.raises(ApplicationFailure) as exc_info:
            run_once("streaming_qkd", seed=0, cfg=bad_cfg)
        assert isinstance(exc_info.value.__cause__, ValueError)


@pytest.mark.skipif(
    importlib.util.find_spec("stim") is None,
    reason="requires the optional 'stim' extra",
)
def test_streaming_qkd_runs_on_stabilizer_backend() -> None:
    topo = line2(link=LinkModel(1e-3, 1.0, 0.0))
    rep = compute_report(
        run_once(
            "streaming_qkd", seed=0, backend="stabilizer", topology=topo, cfg={"duration_s": 0.1}
        )
    )
    assert rep.backend == "stabilizer"
    assert rep.app_success is True
    assert rep.app_utility > 0.1
