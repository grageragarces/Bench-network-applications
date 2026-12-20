"""Tests for adaptive multi-round `nested_purification`."""

from __future__ import annotations

import importlib.util

import pytest

from qnetbench.apps import catalog_apps
from qnetbench.backends.reference.engine import ApplicationFailure
from qnetbench.harness.runner import run_once
from qnetbench.metrics import compute_report
from qnetbench.tenancy import ExecutionModel, TenantSpec, application_utility, run_tenants
from qnetbench.topology import LinkModel, line2
from qnetbench.trace.events import AppOutcomeEvent


def _alice_payload(events) -> dict[str, object]:
    for ev in events:
        if isinstance(ev, AppOutcomeEvent) and ev.role == "alice":
            return ev.payload
    raise AssertionError("missing alice outcome")


def test_nested_purification_noiseless_uses_exact_minimal_pairs() -> None:
    assert "nested_purification" in catalog_apps()
    topo = line2(link=LinkModel(1e-3, 1.0, 0.0))
    events = run_once(
        "nested_purification",
        seed=0,
        topology=topo,
        cfg={"levels": 2, "target_units": 12, "control_rounds": 12},
    )
    rep = compute_report(events)
    pay = _alice_payload(events)

    assert rep.app_success is True
    assert rep.app_utility == 1.0
    assert pay["produced"] == 12
    # Level-2 with zero failures needs exactly 4 * 12 = 48 raw pairs.
    assert pay["raw_consumed"] == 48
    assert pay["pair_yield"] == pytest.approx(0.25)


def test_nested_purification_lifts_fidelity_above_raw_and_adapts_retries() -> None:
    # Analytically, 2-level DEJMPS on F=0.80 Werner lifts fidelity from 0.80 to ~0.909
    # while heralding failures increase raw_consumed well above 4 * target_units.
    noisy = line2(link=LinkModel(1e-3, 0.80, 0.0))
    events = run_once(
        "nested_purification",
        seed=0,
        topology=noisy,
        cfg={"levels": 2, "target_units": 48, "control_rounds": 48, "max_raw_per_unit": 48},
    )
    rep = compute_report(events)
    pay = _alice_payload(events)

    assert rep.app_success is True
    assert float(pay["purified_quality"]) > float(pay["raw_quality"])
    assert float(pay["purified_quality"]) > 0.85
    # Retries consumed strictly more than the noiseless minimum (4 * 48 = 192).
    assert int(pay["raw_consumed"]) > 4 * 48


def test_nested_purification_degrades_under_held_qubit_memory_decay() -> None:
    # Surviving level-1 pairs sit in memory while their sibling level-1 subtree is built.
    link = LinkModel(1 / 160, 0.99, 0.0)
    tenants = [
        TenantSpec(
            "pur", "nested_purification", {"levels": 2, "target_units": 18, "control_rounds": 0}
        ),
        TenantSpec("bg", "qkd", {"rounds": 64}),
    ]
    fresh = run_tenants(
        tenants,
        seed=0,
        link=link,
        classical_latency=1e-3,
        model=ExecutionModel(arrivals="closed_loop", aging="none"),
    )
    decayed = run_tenants(
        tenants,
        seed=0,
        link=link,
        classical_latency=1e-3,
        coherence_time=0.01,
        model=ExecutionModel(arrivals="closed_loop", aging="held_qubits", memory_noise="dephasing"),
    )
    assert application_utility(fresh.traces["pur"]) > 0.9
    assert application_utility(decayed.traces["pur"]) < application_utility(fresh.traces["pur"])


def test_nested_purification_edge_cases_and_validation() -> None:
    zero = compute_report(
        run_once("nested_purification", seed=0, cfg={"target_units": 0, "control_rounds": 0})
    )
    assert zero.app_success is False
    assert zero.app_utility == 0.0

    for bad_cfg in (
        {"levels": 0},
        {"levels": 5},
        {"target_units": -1},
        {"levels": 2, "max_raw_per_unit": 3},
        {"control_rounds": -1},
    ):
        with pytest.raises(ApplicationFailure) as exc_info:
            run_once("nested_purification", seed=0, cfg=bad_cfg)
        assert isinstance(exc_info.value.__cause__, ValueError)


@pytest.mark.skipif(
    importlib.util.find_spec("stim") is None,
    reason="requires the optional 'stim' extra",
)
def test_nested_purification_runs_on_stabilizer_backend() -> None:
    topo = line2(link=LinkModel(1e-3, 1.0, 0.0))
    rep = compute_report(
        run_once(
            "nested_purification",
            seed=0,
            backend="stabilizer",
            topology=topo,
            cfg={"levels": 2, "target_units": 12, "control_rounds": 12},
        )
    )
    assert rep.backend == "stabilizer"
    assert rep.app_success is True
    assert rep.app_utility == 1.0
