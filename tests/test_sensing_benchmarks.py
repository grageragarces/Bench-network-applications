"""Tests for multipartite `ghz_magnetometry` and interferometric `quantum_vlbi`."""

from __future__ import annotations

import math

import pytest

from qnetbench.apps import catalog_apps, get_app
from qnetbench.backends.reference.engine import ApplicationFailure
from qnetbench.harness.runner import run_once
from qnetbench.metrics import compute_report
from qnetbench.tenancy import ExecutionModel, TenantSpec, application_utility, run_tenants
from qnetbench.topology import LinkModel, default_topology, line2, ring
from qnetbench.trace.events import AppOutcomeEvent


def _payload(events, role: str) -> dict[str, object]:
    for ev in events:
        if isinstance(ev, AppOutcomeEvent) and ev.role == role:
            return ev.payload
    raise AssertionError(f"missing {role} outcome")


def test_ghz_magnetometry_estimates_phase_and_degrades_under_noise() -> None:
    assert "ghz_magnetometry" in catalog_apps()
    roles = get_app("ghz_magnetometry").roles()
    assert roles == ["hub", "sensor1", "sensor2", "sensor3"]

    ideal_topo = default_topology(roles, link=LinkModel(1e-3, 1.0, 0.0))
    ideal_events = run_once("ghz_magnetometry", seed=0, topology=ideal_topo, cfg={"rounds": 256})
    ideal_rep = compute_report(ideal_events)
    assert ideal_rep.app_success is True
    assert ideal_rep.app_utility > 0.85
    assert float(_payload(ideal_events, "hub")["error"]) < 0.08

    # Dephasing and depolarizing both degrade X^4 parity sharply.
    for noise in ("depolarizing", "dephasing"):
        noisy_topo = default_topology(roles, link=LinkModel(1e-3, 0.70, 0.0, noise=noise))
        noisy_rep = compute_report(
            run_once("ghz_magnetometry", seed=0, topology=noisy_topo, cfg={"rounds": 256})
        )
        assert noisy_rep.app_utility < ideal_rep.app_utility


def test_ghz_magnetometry_runs_in_multipartite_tenancy_with_memory_decay() -> None:
    topo = ring(4, link=LinkModel(1 / 160, 1.0, 0.0))
    tenants = [
        TenantSpec("mag", "ghz_magnetometry", {"rounds": 64}),
        TenantSpec("bg", "qkd", {"rounds": 64}),
    ]
    placement = {
        "mag": {"hub": "n0", "sensor1": "n1", "sensor2": "n2", "sensor3": "n3"},
        "bg": ("n0", "n2"),
    }
    fresh = run_tenants(
        tenants,
        seed=0,
        link=LinkModel(1 / 160, 1.0, 0.0),
        classical_latency=1e-3,
        model=ExecutionModel(arrivals="closed_loop", aging="none"),
        topology=topo,
        placement=placement,
    )
    decayed = run_tenants(
        tenants,
        seed=0,
        link=LinkModel(1 / 160, 1.0, 0.0),
        classical_latency=1e-3,
        coherence_time=0.01,
        model=ExecutionModel(arrivals="closed_loop", aging="held_qubits", memory_noise="dephasing"),
        topology=topo,
        placement=placement,
    )
    assert application_utility(fresh.traces["mag"]) > 0.8
    assert application_utility(decayed.traces["mag"]) < application_utility(fresh.traces["mag"])


def test_quantum_vlbi_recovers_visibility_and_responds_to_deadlines_and_noise() -> None:
    assert "quantum_vlbi" in catalog_apps()

    fast_ideal = line2(link=LinkModel(5e-4, 1.0, 0.0))
    ideal_events = run_once(
        "quantum_vlbi",
        seed=0,
        topology=fast_ideal,
        cfg={"photons": 256, "simultaneity_window": 1e-2},
    )
    ideal_rep = compute_report(ideal_events)
    ideal_pay = _payload(ideal_events, "alice")
    assert ideal_rep.app_success is True
    assert ideal_rep.app_utility > 0.8
    assert float(ideal_pay["capture_rate"]) > 0.95
    assert float(ideal_pay["visibility"]) > 0.85

    # Slow link misses the simultaneity deadline -> capture_rate and utility collapse.
    slow = line2(link=LinkModel(0.02, 1.0, 0.0))
    slow_events = run_once(
        "quantum_vlbi",
        seed=0,
        topology=slow,
        cfg={"photons": 128, "simultaneity_window": 3e-3},
    )
    slow_rep = compute_report(slow_events)
    assert float(_payload(slow_events, "alice")["capture_rate"]) < 0.3
    assert slow_rep.app_utility < 0.3

    # Noisy link reduces fringe visibility and utility.
    noisy = line2(link=LinkModel(5e-4, 0.55, 0.0, noise="dephasing"))
    noisy_rep = compute_report(
        run_once(
            "quantum_vlbi",
            seed=0,
            topology=noisy,
            cfg={"photons": 256, "simultaneity_window": 1e-2},
        )
    )
    assert noisy_rep.app_utility < 0.5


def test_sensing_benchmarks_edge_cases_and_validation() -> None:
    assert (
        compute_report(run_once("ghz_magnetometry", seed=0, cfg={"rounds": 0})).app_utility == 0.0
    )
    assert compute_report(run_once("quantum_vlbi", seed=0, cfg={"photons": 0})).app_utility == 0.0

    for app, bad_cfg in (
        ("ghz_magnetometry", {"rounds": -1}),
        ("ghz_magnetometry", {"phase": -0.1}),
        ("ghz_magnetometry", {"phase": math.pi}),
        ("ghz_magnetometry", {"phase": math.nan}),
        ("quantum_vlbi", {"photons": -1}),
        ("quantum_vlbi", {"photon_rate_hz": 0.0}),
        ("quantum_vlbi", {"simultaneity_window": -1e-3}),
        ("quantum_vlbi", {"phase": math.nan}),
    ):
        with pytest.raises(ApplicationFailure) as exc_info:
            run_once(app, seed=0, cfg=bad_cfg)
        assert isinstance(exc_info.value.__cause__, ValueError)
