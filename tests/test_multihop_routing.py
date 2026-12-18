"""Multi-hop topologies, NetworkServer k-hop swapping, and routing/matching policies."""

from __future__ import annotations

import statistics

import pytest

from qnetbench.api.types import Demand
from qnetbench.backends.reference.engine import ApplicationFailure
from qnetbench.policies import (
    FidelityAwareRouting,
    MaxEdgeDisjointRouting,
    PendingRequest,
    ShortestPathRouting,
    available_policies,
    expected_path_fidelity,
)
from qnetbench.tenancy import (
    ExecutionModel,
    TenantSpec,
    application_utility,
    contract_satisfaction,
    run_tenants,
)
from qnetbench.topology import LinkModel, chain, dumbbell, graph, grid, ring
from qnetbench.trace.events import EntanglementDelivered, Measurement


def test_standard_multihop_topology_builders() -> None:
    c4 = chain(4)
    assert c4.name == "chain4"
    assert len(c4.nodes) == 4
    assert len(c4.edges()) == 3
    assert c4.shortest_path("n0", "n3") == ["n0", "n1", "n2", "n3"]

    r4 = ring(4)
    assert r4.name == "ring4"
    assert len(r4.edges()) == 4
    assert len(r4.all_simple_paths("n0", "n2")) == 2

    g = grid(2, 3)
    assert g.name == "grid2x3"
    assert len(g.nodes) == 6
    assert len(g.edges()) == 7
    assert len(g.shortest_path("r0c0", "r1c2")) == 4

    db = dumbbell(2, 2, bridge_link=LinkModel(2e-3, 0.9, 0.0))
    assert db.name == "dumbbell2x2"
    assert db.link("h0", "h1").link_fidelity == 0.9
    assert db.shortest_path("L0", "R1") == ["L0", "h0", "h1", "R1"]

    custom = graph(
        "diamond",
        [
            ("a", "b", LinkModel(1e-3, 0.8, 0.0)),
            ("a", "r", LinkModel(1e-3, 0.99, 0.0)),
            ("r", "b", LinkModel(1e-3, 0.99, 0.0)),
        ],
    )
    assert custom.name == "diamond"
    assert custom.neighbors("a") == ("b", "r")
    assert custom.all_simple_paths("a", "b") == [["a", "b"], ["a", "r", "b"]]


@pytest.mark.parametrize("hops", [1, 2, 3, 4])
def test_khop_werner_swap_matches_closed_form(hops: int) -> None:
    f0 = 0.96
    topo = chain(hops + 1, link=LinkModel(1 / 160, f0, 0.0, "depolarizing"))
    run = run_tenants(
        [TenantSpec("q", "qkd", {"rounds": 32})],
        seed=0,
        link=LinkModel(1 / 160, f0, 0.0),
        classical_latency=1e-3,
        model=ExecutionModel(aging="none"),
        topology=topo,
        placement={"q": ("n0", f"n{hops}")},
    )
    # Closed-form k-hop Werner swap fidelity: 1/4 + 3/4 * ((4F - 1)/3)^k.
    w = (4.0 * f0 - 1.0) / 3.0
    expected = 0.25 + 0.75 * (w**hops)
    delivered = [e.actual_fidelity for e in run.traces["q"] if isinstance(e, EntanglementDelivered)]
    assert len(delivered) == 32
    assert all(f == pytest.approx(expected) for f in delivered)
    assert expected_path_fidelity(topo.shortest_path("n0", f"n{hops}"), topo) == pytest.approx(
        expected
    )


def test_khop_heterogeneous_dephasing_swap_matches_analytic() -> None:
    f1, f2, f3 = 0.95, 0.90, 0.92
    topo = chain(
        4,
        edge_links={
            ("n0", "n1"): LinkModel(1 / 160, f1, 0.0, "dephasing"),
            ("n1", "n2"): LinkModel(1 / 160, f2, 0.0, "dephasing"),
            ("n2", "n3"): LinkModel(1 / 160, f3, 0.0, "dephasing"),
        },
    )
    # For pure dephasing links, even parity of Z errors preserves Φ+:
    # F_e2e = (1 + (2f1 - 1)(2f2 - 1)(2f3 - 1)) / 2.
    expected = 0.5 * (1.0 + (2 * f1 - 1) * (2 * f2 - 1) * (2 * f3 - 1))
    run = run_tenants(
        [TenantSpec("q", "qkd", {"rounds": 24})],
        seed=1,
        link=LinkModel(1 / 160, 0.95, 0.0),
        classical_latency=1e-3,
        model=ExecutionModel(aging="none"),
        topology=topo,
        placement={"q": ("n0", "n3")},
    )
    delivered = [e.actual_fidelity for e in run.traces["q"] if isinstance(e, EntanglementDelivered)]
    assert all(f == pytest.approx(expected) for f in delivered)


def test_multihop_hub_memory_decay_reduces_fidelity() -> None:
    topo = chain(4, link=LinkModel(1 / 160, 0.96, 0.0))
    no_decay = run_tenants(
        [TenantSpec("q", "qkd", {"rounds": 32})],
        seed=0,
        link=LinkModel(1 / 160, 0.96, 0.0),
        classical_latency=1e-3,
        model=ExecutionModel(aging="none"),
        topology=topo,
        placement={"q": ("n0", "n3")},
    )
    decayed = run_tenants(
        [TenantSpec("q", "qkd", {"rounds": 32})],
        seed=0,
        link=LinkModel(1 / 160, 0.96, 0.0),
        classical_latency=1e-3,
        coherence_time=0.01,
        topology=topo,
        placement={"q": ("n0", "n3")},
    )
    f_fresh = statistics.fmean(
        e.actual_fidelity for e in no_decay.traces["q"] if isinstance(e, EntanglementDelivered)
    )
    f_decayed = statistics.fmean(
        e.actual_fidelity for e in decayed.traces["q"] if isinstance(e, EntanglementDelivered)
    )
    assert f_decayed < f_fresh


def test_existing_single_link_policies_work_unchanged_on_multihop_topology() -> None:
    topo = dumbbell(2, 2, link=LinkModel(1 / 160, 0.98, 0.0))
    tenants = [
        TenantSpec("gate", "distributed_gate", {"reps": 16}),
        TenantSpec("bg0", "qkd", {"rounds": 96}),
        TenantSpec("bg1", "qkd", {"rounds": 96}),
    ]
    placement = {"gate": ("L0", "R0"), "bg0": ("L1", "R1"), "bg1": ("L0", "R1")}
    fifo = run_tenants(
        tenants,
        seed=0,
        arbitration="policy:fifo",
        link=LinkModel(1 / 160, 0.98, 0.0),
        classical_latency=1e-3,
        model=ExecutionModel(arrivals="closed_loop"),
        topology=topo,
        placement=placement,
    )
    edf = run_tenants(
        tenants,
        seed=0,
        arbitration="policy:edf",
        link=LinkModel(1 / 160, 0.98, 0.0),
        classical_latency=1e-3,
        model=ExecutionModel(arrivals="closed_loop"),
        topology=topo,
        placement=placement,
    )
    assert edf.traces["gate"][-1].t < fifo.traces["gate"][-1].t
    assert edf.manifest()["topology"] == "dumbbell2x2"


def test_routing_policy_ranking_inverts_across_workloads() -> None:
    """Shortest-path vs fidelity-aware routing invert between fidelity-sensitive and
    latency-sensitive workloads on an asymmetric multi-hop topology."""
    fast_noisy = LinkModel(attempt_latency=1e-3, link_fidelity=0.72, fidelity_std=0.0)
    slow_clean = LinkModel(attempt_latency=4e-3, link_fidelity=0.985, fidelity_std=0.0)
    topo = graph(
        "asymmetric_diamond",
        [
            ("a", "b", fast_noisy),
            ("a", "r1", slow_clean),
            ("r1", "r2", slow_clean),
            ("r2", "b", slow_clean),
        ],
    )
    placement = {"t": ("a", "b")}
    base_link = LinkModel(1e-3, 0.95, 0.0)

    # Workload 1: fidelity-sensitive QKD — noisy 1-hop fails QBER, clean 3-hop succeeds.
    qkd_short = statistics.fmean(
        application_utility(
            run_tenants(
                [TenantSpec("t", "qkd", {"rounds": 256})],
                seed=s,
                arbitration="policy:shortest_path",
                link=base_link,
                classical_latency=1e-3,
                model=ExecutionModel(aging="none"),
                topology=topo,
                placement=placement,
            ).traces["t"]
        )
        for s in range(6)
    )
    qkd_fid = statistics.fmean(
        application_utility(
            run_tenants(
                [TenantSpec("t", "qkd", {"rounds": 256})],
                seed=s,
                arbitration="policy:fidelity_aware",
                link=base_link,
                classical_latency=1e-3,
                model=ExecutionModel(aging="none"),
                topology=topo,
                placement=placement,
            ).traces["t"]
        )
        for s in range(6)
    )
    assert qkd_fid > qkd_short
    assert qkd_short == 0.0

    # Workload 2: tight-deadline gate with modest fidelity floor — fast 1-hop meets deadlines,
    # while slow 3-hop misses them.
    gate_spec = [
        TenantSpec(
            "t",
            "distributed_gate",
            {"reps": 16},
            demand_override={"min_fidelity": 0.70, "latency_budget": 0.004},
        )
    ]
    gate_short = statistics.fmean(
        contract_satisfaction(
            run_tenants(
                gate_spec,
                seed=s,
                arbitration="policy:shortest_path",
                link=base_link,
                classical_latency=1e-3,
                model=ExecutionModel(aging="none"),
                topology=topo,
                placement=placement,
            ).traces["t"]
        )
        for s in range(6)
    )
    gate_fid = statistics.fmean(
        contract_satisfaction(
            run_tenants(
                gate_spec,
                seed=s,
                arbitration="policy:fidelity_aware",
                link=base_link,
                classical_latency=1e-3,
                model=ExecutionModel(aging="none"),
                topology=topo,
                placement=placement,
            ).traces["t"]
        )
        for s in range(6)
    )
    assert gate_short > gate_fid


def test_max_edge_disjoint_matching_packs_two_short_requests_over_one_long() -> None:
    topo = chain(4, link=LinkModel(1e-3, 0.98, 0.0))
    matcher = MaxEdgeDisjointRouting()
    pending = [
        PendingRequest(0, "n0", "n3", 1, Demand(), 0.0, "long"),
        PendingRequest(1, "n0", "n1", 1, Demand(), 0.001, "left"),
        PendingRequest(2, "n2", "n3", 1, Demand(), 0.002, "right"),
    ]
    chosen = matcher.select(pending, topo, frozenset(), now=0.002)
    assert {req_id for req_id, _ in chosen} == {1, 2}

    # Also runs end-to-end through `run_tenants`.
    run = run_tenants(
        [
            TenantSpec("long", "qkd", {"rounds": 16}),
            TenantSpec("left", "qkd", {"rounds": 16}),
            TenantSpec("right", "qkd", {"rounds": 16}),
        ],
        seed=0,
        arbitration="policy:max_matching",
        link=LinkModel(1 / 160, 0.98, 0.0),
        classical_latency=1e-3,
        model=ExecutionModel(arrivals="closed_loop"),
        topology=topo,
        placement={"long": ("n0", "n3"), "left": ("n0", "n1"), "right": ("n2", "n3")},
    )
    assert all(len(trace) > 0 for trace in run.traces.values())


def test_routing_policies_registered_and_validation_errors() -> None:
    for name in ("shortest_path", "fidelity_aware", "max_matching"):
        assert name in available_policies()
    assert ShortestPathRouting().name == "shortest_path"
    assert FidelityAwareRouting().name == "fidelity_aware"
    assert MaxEdgeDisjointRouting().name == "max_matching"

    with pytest.raises(ValueError, match="placement"):
        run_tenants([TenantSpec("q", "qkd", {"rounds": 8})], topology=chain(3))
    with pytest.raises(NotImplementedError, match="on_demand"):
        run_tenants(
            [TenantSpec("q", "qkd", {"rounds": 8})],
            topology=chain(3),
            placement={"q": ("n0", "n2")},
            model=ExecutionModel(service="ticks"),
        )


def test_multipath_multi_pair_requests_preserve_causal_delivery_order() -> None:
    """Regression test for #20: n=2 requests on a multi-path graph must never wake
    the tenant before both pairs' EntanglementDelivered timestamps."""
    topo = graph(
        "two_disjoint",
        [
            ("a", "b", LinkModel(50e-3, 0.99, 0.0)),
            ("a", "r", LinkModel(1e-3, 0.99, 0.0)),
            ("r", "b", LinkModel(1e-3, 0.99, 0.0)),
        ],
    )
    for pol in ("fifo", "shortest_path", "fidelity_aware", "max_matching"):
        run = run_tenants(
            [
                TenantSpec("qec", "distributed_syndrome", {"cycles": 4, "basis": "both"}),
                TenantSpec("bg", "qkd", {"rounds": 16}),
            ],
            seed=0,
            arbitration=f"policy:{pol}",
            link=LinkModel(1e-3, 0.99, 0.0),
            classical_latency=1e-3,
            model=ExecutionModel(arrivals="closed_loop"),
            topology=topo,
            placement={"qec": ("a", "b"), "bg": ("a", "r")},
        )
        evs = run.traces["qec"]
        deliv: dict[int, list[float]] = {}
        for ev in evs:
            if isinstance(ev, EntanglementDelivered):
                deliv.setdefault(ev.req_id, []).append(ev.t)
        meas = [ev.t for ev in evs if isinstance(ev, Measurement)]
        for req_id, dtimes in sorted(deliv.items()):
            assert len(dtimes) == 2
            cycle_meas = meas[req_id * 4 : (req_id + 1) * 4]
            assert min(cycle_meas) + 1e-12 >= max(dtimes)


def test_multihop_preserves_bell_diagonal_noise_shape() -> None:
    """Regression test for #21: pure dephasing / bit-flip multi-hop chains must deliver
    matching Bell-diagonal states rather than falling back to Werner pairs."""
    deph_chain = chain(3, link=LinkModel(1 / 160, 0.6, 0.0, "dephasing"))
    z_run = run_tenants(
        [TenantSpec("zcheck", "distributed_syndrome", {"cycles": 24, "basis": "z"})],
        seed=0,
        classical_latency=1e-3,
        model=ExecutionModel(aging="none"),
        topology=deph_chain,
        placement={"zcheck": ("n0", "n2")},
    )
    assert application_utility(z_run.traces["zcheck"]) == 1.0

    flip_chain = chain(3, link=LinkModel(1 / 160, 0.6, 0.0, "bit_flip"))
    x_run = run_tenants(
        [TenantSpec("xcheck", "distributed_syndrome", {"cycles": 24, "basis": "x"})],
        seed=0,
        classical_latency=1e-3,
        model=ExecutionModel(aging="none"),
        topology=flip_chain,
        placement={"xcheck": ("n0", "n2")},
    )
    assert application_utility(x_run.traces["xcheck"]) == 1.0


def test_malformed_policy_order_raises_on_all_servers() -> None:
    """Regression test for #22: Policy.order() dropping or duplicating req_ids must fail fast."""
    from qnetbench.policies import register_policy
    from qnetbench.policies.builtin import _REGISTRY

    class _DroppingPolicy:
        name = "dropping_order_test"

        def order(self, pending: list[PendingRequest], now: float) -> list[int]:
            return [pending[0].req_id]  # drops remaining requests

    register_policy(_DroppingPolicy())
    try:
        # Three contending tenants ensure len(queue) >= 2 at arbitration time.
        tenants = [
            TenantSpec("a", "qkd", {"rounds": 8}),
            TenantSpec("b", "qkd", {"rounds": 8}),
            TenantSpec("c", "qkd", {"rounds": 8}),
        ]
        common = {
            "seed": 0,
            "arbitration": "policy:dropping_order_test",
            "link": LinkModel(1 / 160, 0.99, 0.0),
            "classical_latency": 1e-3,
            "model": ExecutionModel(arrivals="closed_loop"),
        }
        with pytest.raises((ValueError, ApplicationFailure), match="invalid order"):
            run_tenants(tenants, **common)
        with pytest.raises((ValueError, ApplicationFailure), match="invalid order"):
            run_tenants(
                tenants,
                placement={"a": ("L1", "L2"), "b": ("L1", "L3"), "c": ("L1", "L4")},
                **common,
            )
        with pytest.raises((ValueError, ApplicationFailure), match="invalid order"):
            run_tenants(
                tenants,
                topology=chain(3, link=LinkModel(1 / 160, 0.99, 0.0)),
                placement={"a": ("n0", "n2"), "b": ("n0", "n2"), "c": ("n0", "n2")},
                **common,
            )
    finally:
        _REGISTRY.pop("dropping_order_test", None)


def test_bounded_path_enumeration_handles_large_grid() -> None:
    """Regression test for #23: max_paths and routing detour caps prevent grid blowup."""
    g6 = grid(6, 6, link=LinkModel(1 / 160, 0.99, 0.0))
    paths = g6.all_simple_paths("r0c0", "r5c5", max_paths=32)
    assert len(paths) == 32
    assert all(len(p) == 11 for p in paths)  # shortest paths on 6x6 have 10 hops (11 nodes)

    router = FidelityAwareRouting()
    req = PendingRequest(0, "r0c0", "r5c5", 1, Demand(min_fidelity=0.8), 0.0, "t")
    chosen = router.route(req, g6, frozenset())
    assert chosen is not None
    assert chosen[0] == "r0c0" and chosen[-1] == "r5c5"
