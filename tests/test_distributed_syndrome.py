"""Tests for the distributed QEC weight-4 boundary syndrome extraction benchmark."""

from __future__ import annotations

import statistics

import pytest

from qnetbench.apps import available_apps, catalog_apps, get_app
from qnetbench.backends.reference.engine import ApplicationFailure
from qnetbench.harness.runner import run_once
from qnetbench.metrics import compute_report
from qnetbench.tenancy import ExecutionModel, TenantSpec, application_utility, run_tenants
from qnetbench.topology import LinkModel, line2
from qnetbench.trace.events import EntanglementRequested, Measurement

PERFECT = line2(link=LinkModel(link_fidelity=1.0, fidelity_std=0.0))


def test_registered_in_catalog_not_core() -> None:
    assert "distributed_syndrome" in catalog_apps()
    assert "distributed_syndrome" not in available_apps()
    assert get_app("distributed_syndrome").roles() == ["alice", "bob"]


@pytest.mark.parametrize("basis", ["both", "z", "x"])
@pytest.mark.parametrize("seed", range(4))
def test_noiseless_syndrome_extraction_is_exact(basis: str, seed: int) -> None:
    rep = compute_report(
        run_once("distributed_syndrome", seed=seed, topology=PERFECT, cfg={"basis": basis})
    )
    assert rep.app_success
    assert rep.app_utility == 1.0


@pytest.mark.parametrize("basis,expected_n", [("both", 2), ("z", 1), ("x", 1)])
def test_cycle_request_burst_and_contracts(basis: str, expected_n: int) -> None:
    events = run_once(
        "distributed_syndrome",
        seed=0,
        topology=PERFECT,
        cfg={"cycles": 10, "basis": basis},
    )
    reqs = [e for e in events if isinstance(e, EntanglementRequested)]
    assert len(reqs) == 10
    assert all(r.n == expected_n for r in reqs)
    assert all(r.demand.deadline is not None for r in reqs)
    assert all(r.demand.staleness_tolerance is not None for r in reqs)


def test_records_actual_ancilla_measurements() -> None:
    events = run_once(
        "distributed_syndrome",
        seed=0,
        topology=PERFECT,
        cfg={"cycles": 16, "basis": "both"},
    )
    meas = [e for e in events if isinstance(e, Measurement)]
    assert len(meas) == 64  # 2 roles * 2 ancillas * 16 cycles
    assert {m.result for m in meas} == {0, 1}
    assert {m.basis for m in meas} == {"Z", "X"}


@pytest.mark.parametrize("basis,expected", [("both", 0.64), ("z", 0.80), ("x", 0.80)])
def test_werner_noise_matches_closed_form(basis: str, expected: float) -> None:
    # For Werner pairs of fidelity F=0.7: P(correct single check) = (1 + 2F)/3 = 0.8,
    # and the commuting Z^4 and X^4 checks are independent so P(both) = 0.64.
    noisy = line2(link=LinkModel(link_fidelity=0.7, fidelity_std=0.0, noise="depolarizing"))
    utils = [
        compute_report(
            run_once(
                "distributed_syndrome",
                seed=s,
                topology=noisy,
                cfg={"cycles": 64, "basis": basis},
            )
        ).app_utility
        for s in range(16)
    ]
    assert abs(statistics.fmean(utils) - expected) < 0.04


def test_dephasing_and_bit_flip_anisotropy() -> None:
    dephasing = line2(link=LinkModel(link_fidelity=0.7, fidelity_std=0.0, noise="dephasing"))
    bit_flip = line2(link=LinkModel(link_fidelity=0.7, fidelity_std=0.0, noise="bit_flip"))

    # Z^4 check is immune to pure link dephasing; X^4 and both degrade to F.
    z_deph = compute_report(
        run_once(
            "distributed_syndrome",
            seed=0,
            topology=dephasing,
            cfg={"cycles": 64, "basis": "z"},
        )
    ).app_utility
    both_deph = statistics.fmean(
        compute_report(
            run_once(
                "distributed_syndrome",
                seed=s,
                topology=dephasing,
                cfg={"cycles": 64, "basis": "both"},
            )
        ).app_utility
        for s in range(12)
    )
    assert z_deph == 1.0
    assert abs(both_deph - 0.7) < 0.05

    # X^4 check is immune to pure link bit-flips; Z^4 and both degrade to F.
    x_flip = compute_report(
        run_once(
            "distributed_syndrome",
            seed=0,
            topology=bit_flip,
            cfg={"cycles": 64, "basis": "x"},
        )
    ).app_utility
    both_flip = statistics.fmean(
        compute_report(
            run_once(
                "distributed_syndrome",
                seed=s,
                topology=bit_flip,
                cfg={"cycles": 64, "basis": "both"},
            )
        ).app_utility
        for s in range(12)
    )
    assert x_flip == 1.0
    assert abs(both_flip - 0.7) < 0.05


def test_concurrent_tenancy_and_held_qubit_dephasing() -> None:
    tenants = [
        TenantSpec("qec", "distributed_syndrome", {"cycles": 16, "basis": "both"}),
        TenantSpec("bg", "qkd", {"rounds": 64}),
    ]
    link = LinkModel(1.0 / 160, 1.0, 0.0)
    model = ExecutionModel(arrivals="closed_loop", aging="held_qubits", memory_noise="dephasing")

    fresh = run_tenants(
        tenants, seed=0, arbitration="policy:fifo", link=link, classical_latency=1e-3, model=model
    )
    decayed = run_tenants(
        tenants,
        seed=0,
        arbitration="policy:fifo",
        link=link,
        classical_latency=1e-3,
        coherence_time=0.02,
        model=model,
    )
    assert application_utility(fresh.traces["qec"]) == 1.0
    assert application_utility(decayed.traces["qec"]) < 0.9


def test_invalid_basis_raises() -> None:
    with pytest.raises(ApplicationFailure, match="basis") as exc:
        run_once("distributed_syndrome", seed=0, topology=PERFECT, cfg={"basis": "y"})
    assert isinstance(exc.value.__cause__, ValueError)
