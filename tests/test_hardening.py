"""Regression tests for input validation and edge-case hardening across qnetbench."""

from __future__ import annotations

import importlib.util
import math

import numpy as np
import pytest

from qnetbench.apps.dqc import DQC
from qnetbench.backends.reference.engine import ApplicationFailure, Engine
from qnetbench.backends.reference.qstate import Register
from qnetbench.circuits import Circuit, Op, ghz, graph_state, hea, iqp, qft, random_circuit
from qnetbench.contention import Tenant, simulate
from qnetbench.harness.runner import run_once
from qnetbench.metrics import compute_report
from qnetbench.policies.builtin import Fifo
from qnetbench.topology import LinkModel, line2


def test_link_model_rejects_invalid_parameters() -> None:
    with pytest.raises(ValueError, match="attempt_latency"):
        LinkModel(attempt_latency=-1.0)
    with pytest.raises(ValueError, match="attempt_latency"):
        LinkModel(attempt_latency=math.nan)
    with pytest.raises(ValueError, match="attempt_latency"):
        LinkModel(attempt_latency=math.inf)
    with pytest.raises(ValueError, match="link_fidelity"):
        LinkModel(link_fidelity=1.5)
    with pytest.raises(ValueError, match="link_fidelity"):
        LinkModel(link_fidelity=-0.1)
    with pytest.raises(ValueError, match="link_fidelity"):
        LinkModel(link_fidelity=math.nan)
    with pytest.raises(ValueError, match="fidelity_std"):
        LinkModel(fidelity_std=-0.01)
    with pytest.raises(ValueError, match="noise"):
        LinkModel(noise="bogus")  # type: ignore[arg-type]


def test_engine_rejects_non_finite_times_and_quantum_money_rejects_nan_hold_time() -> None:
    engine = Engine()
    proc = engine.spawn(lambda: None, name="noop")
    with pytest.raises(ValueError, match="finite"):
        engine.schedule(proc, math.nan)
    with pytest.raises(ValueError, match="finite"):
        engine.schedule(proc, math.inf)
    with pytest.raises(ValueError, match="finite"):
        engine.call_at(math.nan, lambda: None)
    with pytest.raises(ValueError, match="finite"):
        engine.call_later(math.inf, lambda: None)

    with pytest.raises(ApplicationFailure) as exc_info:
        run_once("quantum_money", seed=0, cfg={"hold_time": math.nan})
    assert isinstance(exc_info.value.__cause__, ValueError)


def test_backend_rejects_invalid_pair_age_and_coherence_time() -> None:
    with pytest.raises(ValueError, match="pair_age"):
        run_once("qkd", seed=0, pair_age=-0.01)
    with pytest.raises(ValueError, match="pair_age"):
        run_once("qkd", seed=0, pair_age=math.nan)
    with pytest.raises(ValueError, match="coherence_time"):
        run_once("qkd", seed=0, pair_age=0.01, coherence_time=0.0)
    with pytest.raises(ValueError, match="coherence_time"):
        run_once("qkd", seed=0, pair_age=0.01, coherence_time=-1.0)
    with pytest.raises(ValueError, match="coherence_time"):
        run_once("qkd", seed=0, pair_age=0.01, coherence_time=math.nan)

    from qnetbench.tenancy import TenantSpec, run_tenants

    with pytest.raises(ValueError, match="coherence_time"):
        run_tenants([TenantSpec("q", "qkd", {"rounds": 4})], coherence_time=0.0)
    with pytest.raises(ValueError, match="classical_latency"):
        run_tenants([TenantSpec("q", "qkd", {"rounds": 4})], classical_latency=math.nan)


def test_circuit_builders_and_ir_validate_dimensions() -> None:
    for fn in (ghz, graph_state, qft, random_circuit, iqp, hea):
        with pytest.raises(ValueError, match="at least 1 qubit"):
            fn(0)
        with pytest.raises(ValueError, match="at least 1 qubit"):
            fn(-2)
    with pytest.raises(ValueError, match="depth"):
        random_circuit(4, depth=-1)
    with pytest.raises(ValueError, match="depth"):
        hea(4, depth=-1)
    with pytest.raises(ValueError, match="partition length"):
        Circuit(n_qubits=2, partition=(0,), ops=[])
    with pytest.raises(ValueError, match="outside"):
        Circuit(n_qubits=1, partition=(0,), ops=[Op("H", (1,))])


def test_register_rejects_invalid_bell_weights() -> None:
    reg = Register(np.random.default_rng(0))
    for bad in ((0.0, 0.0, 0.0, 0.0), (1.0, -0.1, 0.0, 0.0), (math.nan, 1.0, 0.0, 0.0)):
        with pytest.raises(ValueError, match="Bell weights"):
            reg.make_bell_pair(1.0, weights=bad)


def test_contention_simulate_validates_inputs_and_policy_order() -> None:
    tenants = [Tenant("qkd", 0.9, None, 4, 0.01)]
    with pytest.raises(ValueError, match="capacity"):
        simulate(tenants, Fifo(), capacity=0.0, link_fidelity=0.99, coherence_time=0.25)
    with pytest.raises(ValueError, match="link_fidelity"):
        simulate(tenants, Fifo(), capacity=160.0, link_fidelity=1.2, coherence_time=0.25)
    with pytest.raises(ValueError, match="coherence_time"):
        simulate(tenants, Fifo(), capacity=160.0, link_fidelity=0.99, coherence_time=0.0)

    class BrokenPolicy:
        name = "broken"

        def order(self, pending, now):
            return []

    with pytest.raises(ValueError, match="invalid order"):
        simulate(tenants, BrokenPolicy(), capacity=160.0, link_fidelity=0.99, coherence_time=0.25)


@pytest.mark.skipif(
    importlib.util.find_spec("stim") is None,
    reason="requires the optional 'stim' extra (pip install qnetbench[stim])",
)
def test_dqc_handles_more_than_255_qubits_per_node_on_stabilizer() -> None:
    from qnetbench.backends.stabilizer import StabilizerBackend

    app = DQC(ghz(512))
    topo = line2(link=LinkModel(1e-3, 1.0, 0.0))
    events = StabilizerBackend(topo, seed=0).run(app, {}, {"alice": "alice", "bob": "bob"})
    rep = compute_report(events)
    assert rep.app_success is True
    assert rep.app_utility == 1.0
