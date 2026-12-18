"""Tests for quantum_money (long-lived storage) and quantum_digital_signatures (high coupling)."""

from __future__ import annotations

import statistics

import pytest

from qnetbench.apps import available_apps, catalog_apps, get_app
from qnetbench.backends.reference import ReferenceBackend
from qnetbench.harness.runner import run_once
from qnetbench.metrics import compute_report
from qnetbench.topology import LinkModel, star
from qnetbench.trace.events import EntanglementRequested, Measurement, QubitSent

MONEY_PERFECT = star(
    "holder", ["bank", "verifier"], link=LinkModel(link_fidelity=1.0, fidelity_std=0.0)
)
QDS_PERFECT = star(
    "signer", ["recipient", "forwarder"], link=LinkModel(link_fidelity=1.0, fidelity_std=0.0)
)


# ---------------------------------------------------------------------------
# quantum_money
# ---------------------------------------------------------------------------


def test_quantum_money_registered_in_catalog_not_core() -> None:
    assert "quantum_money" in catalog_apps()
    assert "quantum_money" not in available_apps()
    assert get_app("quantum_money").roles() == ["holder", "bank", "verifier"]


@pytest.mark.parametrize("seed", range(4))
def test_quantum_money_noiseless_acceptance(seed: int) -> None:
    rep = compute_report(run_once("quantum_money", seed=seed, topology=MONEY_PERFECT))
    assert rep.app_success
    assert rep.app_utility == 1.0


def test_quantum_money_two_hop_qsend_and_measurements() -> None:
    events = run_once(
        "quantum_money",
        seed=0,
        topology=MONEY_PERFECT,
        cfg={"tokens": 6, "token_qubits": 4, "hold_time": 0.005},
    )
    sent = [e for e in events if isinstance(e, QubitSent)]
    pairs = [e for e in events if isinstance(e, EntanglementRequested)]
    meas = [e for e in events if isinstance(e, Measurement)]

    assert len(pairs) == 0
    assert len(sent) == 48  # 6 tokens * 4 qubits * 2 hops
    assert sum(1 for e in sent if e.src == "bank" and e.dst == "holder") == 24
    assert sum(1 for e in sent if e.src == "holder" and e.dst == "verifier") == 24
    assert len(meas) == 24
    assert all(m.node == "verifier" for m in meas)
    assert {m.result for m in meas} == {0, 1}


def test_quantum_money_two_hop_channel_degradation_matches_closed_form() -> None:
    # Two depolarizing hops at F=0.85 -> per-qubit survival = 1 - 2*0.1*0.9 = 0.82;
    # 4-qubit token acceptance = 0.82^4 ≈ 0.4521.
    noisy = star(
        "holder", ["bank", "verifier"], link=LinkModel(link_fidelity=0.85, fidelity_std=0.0)
    )
    utils = [
        compute_report(
            run_once(
                "quantum_money",
                seed=s,
                topology=noisy,
                cfg={"tokens": 32, "token_qubits": 4, "hold_time": 0.0},
            )
        ).app_utility
        for s in range(12)
    ]
    assert abs(statistics.fmean(utils) - (0.82**4)) < 0.05


def test_quantum_money_degrades_with_hold_time_under_memory_decoherence() -> None:
    app = get_app("quantum_money")
    roles_map = {r: r for r in app.roles()}

    def run_with_hold(hold_time: float, coherence_time: float) -> float:
        utils: list[float] = []
        for s in range(8):
            backend = ReferenceBackend(MONEY_PERFECT, seed=s)
            backend.enable_memory(coherence_time, "dephasing")
            events = backend.run(
                app,
                {"tokens": 16, "token_qubits": 4, "hold_time": hold_time},
                roles_map,
            )
            utils.append(compute_report(events).app_utility)
        return statistics.fmean(utils)

    no_hold = run_with_hold(hold_time=0.0, coherence_time=0.05)
    long_hold = run_with_hold(hold_time=0.15, coherence_time=0.05)
    assert no_hold > 0.80
    assert long_hold < no_hold - 0.30


# ---------------------------------------------------------------------------
# quantum_digital_signatures
# ---------------------------------------------------------------------------


def test_qds_registered_in_catalog_not_core() -> None:
    assert "quantum_digital_signatures" in catalog_apps()
    assert "quantum_digital_signatures" not in available_apps()
    assert get_app("quantum_digital_signatures").roles() == ["signer", "recipient", "forwarder"]


@pytest.mark.parametrize("seed", range(4))
def test_qds_noiseless_verification_is_exact(seed: int) -> None:
    rep = compute_report(run_once("quantum_digital_signatures", seed=seed, topology=QDS_PERFECT))
    assert rep.app_success
    assert rep.app_utility == 1.0


def test_qds_exceeds_previous_classical_coupling_ceiling() -> None:
    rep = compute_report(
        run_once("quantum_digital_signatures", seed=0, topology=QDS_PERFECT, cfg={"rounds": 32})
    )
    assert rep.n_delivered == 64  # 2 EPR pairs per signed message
    assert rep.msgs_per_pair == pytest.approx(5.5)
    assert rep.msgs_per_pair > 2.33  # beats dqc_ghz4's previous suite ceiling


def test_qds_matches_werner_acceptance_and_collapses_below_threshold() -> None:
    # At F=0.90: single-pair match = (1+2F)/3 = 0.9333 -> joint = 0.8711 (mismatch 0.129 <= 0.25).
    good = star(
        "signer", ["recipient", "forwarder"], link=LinkModel(link_fidelity=0.90, fidelity_std=0.0)
    )
    good_utils = [
        compute_report(
            run_once("quantum_digital_signatures", seed=s, topology=good, cfg={"rounds": 64})
        ).app_utility
        for s in range(10)
    ]
    expected_good = ((1.0 + 2.0 * 0.90) / 3.0) ** 2
    assert abs(statistics.fmean(good_utils) - expected_good) < 0.05

    # At F=0.60: joint match = (2.2/3)^2 ≈ 0.538 -> mismatch 0.462 > 0.25 -> utility collapses to 0.
    noisy = star(
        "signer", ["recipient", "forwarder"], link=LinkModel(link_fidelity=0.60, fidelity_std=0.0)
    )
    assert all(
        compute_report(
            run_once("quantum_digital_signatures", seed=s, topology=noisy, cfg={"rounds": 64})
        ).app_utility
        == 0.0
        for s in range(6)
    )
