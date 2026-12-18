"""Multipartite (>2-role) concurrent multi-tenant execution over `Topology`."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from qnetbench.metrics import compute_report
from qnetbench.tenancy import (
    ExecutionModel,
    TenantSpec,
    application_utility,
    run_tenants,
)
from qnetbench.topology import LinkModel, chain, grid, ring, star
from qnetbench.trace.io import read_trace


@pytest.mark.parametrize("policy", ["fifo", "edf", "fidelity_aware", "max_matching"])
def test_conference_key_contends_with_two_party_tenants_on_ring(policy: str) -> None:
    topo = ring(4, link=LinkModel(1 / 160, 0.995, 0.0))
    tenants = [
        TenantSpec("ck", "conference_key", {"rounds": 16}),
        TenantSpec("gate", "distributed_gate", {"reps": 8}),
        TenantSpec("key", "qkd", {"rounds": 32}),
    ]
    placement = {
        "ck": {"hub": "n0", "leaf1": "n1", "leaf2": "n2", "leaf3": "n3"},
        "gate": ("n1", "n3"),
        "key": ("n0", "n2"),
    }
    run = run_tenants(
        tenants,
        seed=0,
        arbitration=f"policy:{policy}",
        link=LinkModel(1 / 160, 0.995, 0.0),
        classical_latency=1e-3,
        model=ExecutionModel(arrivals="closed_loop", aging="none"),
        topology=topo,
        placement=placement,
    )
    assert set(run.traces) == {"ck", "gate", "key"}
    assert compute_report(run.traces["ck"]).n_delivered == 48  # 3 pairs * 16 rounds
    assert application_utility(run.traces["ck"]) > 0.7
    assert application_utility(run.traces["gate"]) > 0.7


def test_anonymous_and_qds_share_grid_with_qkd() -> None:
    topo = grid(2, 2, link=LinkModel(1 / 160, 1.0, 0.0))
    tenants = [
        TenantSpec("anon", "anonymous_transmission", {"rounds": 8}),
        TenantSpec("qds", "quantum_digital_signatures", {"rounds": 8}),
        TenantSpec("qkd", "qkd", {"rounds": 32}),
    ]
    placement = {
        "anon": {"charlie": "r0c0", "alice": "r0c1", "bob": "r1c0"},
        "qds": {"signer": "r1c1", "recipient": "r0c1", "forwarder": "r1c0"},
        "qkd": ("r0c0", "r1c1"),
    }
    run = run_tenants(
        tenants,
        seed=1,
        arbitration="policy:max_matching",
        link=LinkModel(1 / 160, 1.0, 0.0),
        classical_latency=1e-3,
        model=ExecutionModel(arrivals="closed_loop", aging="none"),
        topology=topo,
        placement=placement,
    )
    assert application_utility(run.traces["anon"]) == 1.0
    assert application_utility(run.traces["qds"]) == 1.0
    assert compute_report(run.traces["qkd"]).app_success


def test_five_party_star_switch_routing_runs_beside_qkd() -> None:
    topo = star("h", ["a", "b", "c", "d"], link=LinkModel(1 / 160, 1.0, 0.0))
    tenants = [
        TenantSpec("ssr", "star_switch_routing", {"rounds": 4}),
        TenantSpec("bg", "qkd", {"rounds": 16}),
    ]
    placement = {
        "ssr": {"hub": "h", "leaf0": "a", "leaf1": "b", "leaf2": "c", "leaf3": "d"},
        "bg": ("a", "c"),
    }
    run = run_tenants(
        tenants,
        seed=0,
        arbitration="policy:shortest_path",
        link=LinkModel(1 / 160, 1.0, 0.0),
        classical_latency=1e-3,
        model=ExecutionModel(arrivals="closed_loop", aging="none"),
        topology=topo,
        placement=placement,
    )
    assert application_utility(run.traces["ssr"]) == 1.0
    assert compute_report(run.traces["ssr"]).n_delivered == 32  # 8 pairs * 4 rounds


def test_manifest_and_write_roundtrip_with_mixed_placements(tmp_path: Path) -> None:
    topo = ring(4, link=LinkModel(1 / 160, 1.0, 0.0))
    placement = {
        "anon": {"charlie": "n0", "alice": "n1", "bob": "n2"},
        "qkd": ("n2", "n3"),
    }
    run = run_tenants(
        [
            TenantSpec("anon", "anonymous_transmission", {"rounds": 4}),
            TenantSpec("qkd", "qkd", {"rounds": 16}),
        ],
        seed=0,
        link=LinkModel(1 / 160, 1.0, 0.0),
        classical_latency=1e-3,
        model=ExecutionModel(arrivals="closed_loop", aging="none"),
        topology=topo,
        placement=placement,
    )
    run.write(tmp_path)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["topology"] == "ring4"
    assert manifest["placement"] == {
        "anon": {"charlie": "n0", "alice": "n1", "bob": "n2"},
        "qkd": ["n2", "n3"],
    }
    assert len(list(read_trace(tmp_path / "anon.jsonl"))) > 0
    assert len(list(read_trace(tmp_path / "qkd.jsonl"))) > 0


def test_memory_decoherence_reaches_multipartite_tenant() -> None:
    topo = chain(4, link=LinkModel(1 / 160, 1.0, 0.0))
    tenants = [
        TenantSpec("ck", "conference_key", {"rounds": 24}),
        TenantSpec("bg", "qkd", {"rounds": 64}),
    ]
    placement = {
        "ck": {"hub": "n0", "leaf1": "n1", "leaf2": "n2", "leaf3": "n3"},
        "bg": ("n0", "n3"),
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
        model=ExecutionModel(arrivals="closed_loop", aging="held_qubits"),
        topology=topo,
        placement=placement,
    )
    assert application_utility(fresh.traces["ck"]) == 1.0
    assert application_utility(decayed.traces["ck"]) < 1.0


def test_multipartite_placement_validation_errors() -> None:
    topo = ring(4, link=LinkModel(1 / 160, 1.0, 0.0))
    anon = [TenantSpec("a", "anonymous_transmission", {"rounds": 4})]

    # Without topology -> NotImplementedError
    with pytest.raises(NotImplementedError, match="topology"):
        run_tenants(anon)

    # 3-role app given 2-tuple -> ValueError
    with pytest.raises(ValueError, match="3 roles"):
        run_tenants(anon, topology=topo, placement={"a": ("n0", "n1")})

    # Wrong role keys -> ValueError
    with pytest.raises(ValueError, match="must match its roles"):
        run_tenants(
            anon,
            topology=topo,
            placement={"a": {"charlie": "n0", "alice": "n1", "wrong": "n2"}},
        )

    # Two roles mapped to same node -> ValueError
    with pytest.raises(ValueError, match="distinct nodes"):
        run_tenants(
            anon,
            topology=topo,
            placement={"a": {"charlie": "n0", "alice": "n0", "bob": "n2"}},
        )

    # Role dict passed to star-switch (topology=None) -> ValueError
    with pytest.raises(ValueError, match="2-tuple"):
        run_tenants(
            [TenantSpec("q", "qkd", {"rounds": 8})],
            placement={"q": {"alice": "L1", "bob": "L2"}},
        )


def test_two_role_dict_placement_matches_tuple_placement() -> None:
    topo = chain(3, link=LinkModel(1 / 160, 0.99, 0.0))
    tenants = [TenantSpec("q", "qkd", {"rounds": 16})]
    as_tuple = run_tenants(
        tenants,
        seed=3,
        link=LinkModel(1 / 160, 0.99, 0.0),
        classical_latency=1e-3,
        model=ExecutionModel(arrivals="closed_loop", aging="none"),
        topology=topo,
        placement={"q": ("n0", "n2")},
    )
    as_dict = run_tenants(
        tenants,
        seed=3,
        link=LinkModel(1 / 160, 0.99, 0.0),
        classical_latency=1e-3,
        model=ExecutionModel(arrivals="closed_loop", aging="none"),
        topology=topo,
        placement={"q": {"alice": "n0", "bob": "n2"}},
    )
    assert as_dict.traces["q"] == as_tuple.traces["q"]
    assert as_dict.manifest()["placement"] == {"q": {"alice": "n0", "bob": "n2"}}
