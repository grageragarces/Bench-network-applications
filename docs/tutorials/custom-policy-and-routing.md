# Tutorial: Write, route, and score a custom policy

This tutorial walks through building your own scheduling and multi-hop routing
policy against the `qnetbench.policies` seam, benchmarking it against the built-in
baselines (`fifo`, `fidelity_first`, `edf`) across all five canonical multi-tenant
scenarios with `qnetbench score`, and testing custom path selection on a
heterogeneous multi-hop topology.

## 1. Write a stateful single-link / star-switch policy

A policy needs no base class — just a `name` and an `order(pending, now)` method
returning a deterministic permutation of `[p.req_id for p in pending]`. Optional
`reset()` and `on_delivery(request, fidelity, at)` hooks let it track per-tenant
history cleanly across runs.

Save the following as `my_scheduler.py`:

```python
from __future__ import annotations

import math

from qnetbench.policies import PendingRequest


class SlackFairScheduler:
    """Serve urgent deadline requests first; break ties by longest-unserved tenant."""

    name = "slack_fair"

    def __init__(self, urgent_slack: float = 0.015) -> None:
        self.urgent_slack = urgent_slack
        self._last_served: dict[str, float] = {}

    def reset(self) -> None:
        self._last_served.clear()

    def on_delivery(self, request: PendingRequest, fidelity: float, at: float) -> None:
        self._last_served[request.tenant] = at

    def order(self, pending: list[PendingRequest], now: float) -> list[int]:
        def key(p: PendingRequest) -> tuple[int, float, float, float, int]:
            deadline = p.effective_deadline()
            slack = deadline - now if math.isfinite(deadline) else math.inf
            is_urgent = 0 if slack <= self.urgent_slack else 1
            unserved = -(now - self._last_served.get(p.tenant, 0.0))
            return (is_urgent, slack, unserved, p.request_time, p.req_id)

        return [p.req_id for p in sorted(pending, key=key)]
```

Always end your sort key with `(p.request_time, p.req_id)` so ties break
deterministically and preserve reproducibility.

## 2. Score it on the canonical scenarios

Point `qnetbench score` at `module:Object` (either a zero-argument class or an
already-instantiated object). By default, `qnetbench score` evaluates your policy
alongside the three built-in baselines (`fifo`, `fidelity_first`, `edf`):

```bash
PYTHONPATH=. qnetbench score --policy my_scheduler:SlackFairScheduler --seeds 8
```

To focus on specific scenarios or emit machine-readable JSON for plots/tables:

```bash
PYTHONPATH=. qnetbench score \
    --policy my_scheduler:SlackFairScheduler \
    --scenario verifiers --scenario switch \
    --seeds 16 --json
```

From Python, call `score_policies` directly (registering the instance or passing its
`module:Object` spec):

```python
from qnetbench.policies import register_policy
from qnetbench.scenarios import render_scores, score_policies

register_policy(SlackFairScheduler(), replace=True)
scores = score_policies(
    ["fifo", "edf", "fidelity_first", "slack_fair"],
    scenarios=["verifiers", "switch"],
    seeds=4,
)
print(render_scores(scores))
```

## 3. Add a multi-hop routing hook (`route`)

On a multi-hop [`Topology`](../guide/topologies.md), `NetworkServer` checks
whether your policy defines `route(request, topology, busy_edges)` (per-request
path selection) or `select(pending, topology, busy_edges, now)` (joint batch
matching).

Here is a router that picks the fewest-hop idle simple path (avoiding `busy_edges`)
that clears `request.demand.min_fidelity`, falling back to the highest-fidelity idle
path when none clears the bar:

```python
from qnetbench.policies import Path, PendingRequest
from qnetbench.policies.routing import expected_path_fidelity
from qnetbench.topology import Edge, Topology


class ThresholdAwareRouter:
    """EDF ordering paired with fidelity-threshold-aware multi-hop path selection."""

    name = "threshold_router"

    def order(self, pending: list[PendingRequest], now: float) -> list[int]:
        ranked = sorted(
            pending,
            key=lambda p: (p.effective_deadline(), -p.demand.min_fidelity, p.request_time, p.req_id),
        )
        return [p.req_id for p in ranked]

    def route(
        self,
        request: PendingRequest,
        topology: Topology,
        busy_edges: frozenset[Edge],
    ) -> Path | None:
        candidates = topology.all_simple_paths(
            request.src, request.dst, excluded_edges=busy_edges, max_paths=16
        )
        if not candidates:
            return None
        scored = [(expected_path_fidelity(path, topology), len(path), path) for path in candidates]
        passing = [item for item in scored if item[0] >= request.demand.min_fidelity]
        pool = passing or scored
        # Among paths that meet the fidelity bar, prefer fewest hops (then highest fidelity).
        if passing:
            pool.sort(key=lambda item: (item[1], -item[0], item[2]))
        else:
            pool.sort(key=lambda item: (-item[0], item[1], item[2]))
        return pool[0][2]
```

## 4. Compare routers on a heterogeneous multi-hop ring

Build an asymmetric 4-node ring with one direct noisy shortcut (`n0`–`n2`, $F = 0.86$)
and a high-fidelity 2-hop bypass (`n0`–`n1`–`n2`, $F = 0.99$ each), then compare
`shortest_path`, `fidelity_aware`, `max_matching`, and `threshold_router`:

```python
from qnetbench.policies import register_policy
from qnetbench.tenancy import (
    ExecutionModel,
    TenantSpec,
    application_utility,
    contract_satisfaction,
    run_tenants,
)
from qnetbench.topology import LinkModel, graph

topo = graph(
    "asymmetric-ring",
    [
        ("n0", "n1", LinkModel(1 / 160, 0.99, 0.0)),
        ("n1", "n2", LinkModel(1 / 160, 0.99, 0.0)),
        ("n2", "n3", LinkModel(1 / 160, 0.99, 0.0)),
        ("n3", "n0", LinkModel(1 / 160, 0.99, 0.0)),
        ("n0", "n2", LinkModel(1 / 160, 0.86, 0.0)),  # noisy 1-hop shortcut
    ],
)

register_policy(ThresholdAwareRouter(), replace=True)

tenants = [
    TenantSpec("qkd", "qkd", {"rounds": 64}),
    TenantSpec("gate", "distributed_gate", {"reps": 24}),
]
placement = {"qkd": ("n0", "n2"), "gate": ("n0", "n2")}

for policy_name in ("shortest_path", "fidelity_aware", "max_matching", "threshold_router"):
    run = run_tenants(
        tenants,
        arbitration=f"policy:{policy_name}",
        seed=0,
        link=LinkModel(1 / 160, 0.99, 0.0),
        classical_latency=1e-3,
        model=ExecutionModel(arrivals="closed_loop", aging="none"),
        topology=topo,
        placement=placement,
    )
    print(
        f"{policy_name:18s}",
        f"qkd_util={application_utility(run.traces['qkd']):.3f}",
        f"gate_util={application_utility(run.traces['gate']):.3f}",
        f"qkd_sat={contract_satisfaction(run.traces['qkd']):.3f}",
    )
```

Notice how `shortest_path` takes the noisy 1-hop shortcut (`n0`–`n2`, violating QKD's
`min_fidelity=0.90`), whereas `fidelity_aware` and `threshold_router` route around
the shortcut onto the cleaner 2-hop paths (`n0`–`n1`–`n2` or `n0`–`n3`–`n2`).

## Next

- See [Arbitration and routing](../guide/policies.md) for the full `Policy` protocol
  and `select()` batch-matching hook.
- See [Concurrent & multipartite tenancy](../guide/tenancy.md) for `ExecutionModel`
  options (`held_qubits`, `missed_deadline="drop"`, star switches, and multi-hop).
