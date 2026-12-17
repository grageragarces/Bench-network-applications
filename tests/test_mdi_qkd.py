"""Tests for Measurement-Device-Independent QKD (mdi_qkd)."""

from __future__ import annotations

import statistics

import pytest

from qnetbench.apps import available_apps, catalog_apps, get_app
from qnetbench.harness.runner import run_once
from qnetbench.metrics import compute_report
from qnetbench.topology import LinkModel, star
from qnetbench.trace.events import AppOutcomeEvent, EntanglementRequested, Measurement, QubitSent

PERFECT = star("charlie", ["alice", "bob"], link=LinkModel(link_fidelity=1.0, fidelity_std=0.0))


def test_registered_in_catalog_not_core() -> None:
    assert "mdi_qkd" in catalog_apps()
    assert "mdi_qkd" not in available_apps()
    assert get_app("mdi_qkd").roles() == ["charlie", "alice", "bob"]


@pytest.mark.parametrize("seed", range(6))
def test_noiseless_mdi_qkd_has_zero_qber_and_untrusted_hub_non_scoring(seed: int) -> None:
    events = run_once("mdi_qkd", seed=seed, topology=PERFECT)
    rep = compute_report(events)
    assert rep.app_success
    assert rep.app_utility > 0.15

    outcomes = {e.role: e for e in events if isinstance(e, AppOutcomeEvent)}
    assert outcomes["charlie"].scores is False
    assert outcomes["alice"].scores is True
    assert outcomes["bob"].scores is True
    assert outcomes["alice"].payload["qber"] == 0.0
    assert outcomes["bob"].payload["qber"] == 0.0


def test_convergent_multi_sender_qsend_and_bsm_measurements() -> None:
    events = run_once("mdi_qkd", seed=0, topology=PERFECT, cfg={"rounds": 32})
    sent = [e for e in events if isinstance(e, QubitSent)]
    pairs = [e for e in events if isinstance(e, EntanglementRequested)]
    meas = [e for e in events if isinstance(e, Measurement)]

    assert len(pairs) == 0
    assert len(sent) == 64
    assert sum(1 for e in sent if e.src == "alice" and e.dst == "charlie") == 32
    assert sum(1 for e in sent if e.src == "bob" and e.dst == "charlie") == 32
    assert len(meas) == 64  # 2 Z measurements per BSM round
    assert all(m.node == "charlie" for m in meas)
    assert {m.result for m in meas} == {0, 1}


def test_qber_compounds_both_arms_analytically() -> None:
    # Depolarizing fidelity F = 0.85 on each arm: e = 2(1 - F)/3 = 0.10,
    # compounded QBER = 2 e (1 - e) = 0.18 (well above the 0.11 threshold,
    # even though single-link BB84 has QBER = 0.10 < 0.11 at the same F).
    noisy = star("charlie", ["alice", "bob"], link=LinkModel(link_fidelity=0.85, fidelity_std=0.0))
    qbers: list[float] = []
    successes = 0
    for s in range(6):
        events = run_once("mdi_qkd", seed=s, topology=noisy, cfg={"rounds": 1024})
        rep = compute_report(events)
        if rep.app_success:
            successes += 1
        alice = next(
            e for e in events if isinstance(e, AppOutcomeEvent) and e.role == "alice"
        )
        qbers.append(float(alice.payload["qber"]))  # type: ignore[arg-type]

    expected_qber = 2.0 * (2.0 * 0.15 / 3.0) * (1.0 - 2.0 * 0.15 / 3.0)
    assert abs(statistics.fmean(qbers) - expected_qber) < 0.025
    assert successes == 0


def test_succeeds_at_high_fidelity() -> None:
    good = star("charlie", ["alice", "bob"], link=LinkModel(link_fidelity=0.96, fidelity_std=0.0))
    rep = compute_report(run_once("mdi_qkd", seed=0, topology=good, cfg={"rounds": 512}))
    assert rep.app_success
    assert rep.app_utility > 0.15
