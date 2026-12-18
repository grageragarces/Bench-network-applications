# Arbitration and routing

When several requests for entanglement contend for a link, a star switch, or a
multi-hop network, a `Policy` decides which requests are served next and — on
multi-hop topologies — along which paths.

!!! warning "Policies do not change a single-application run"

    `qnetbench run bqc --arbitration policy:edf` is accepted and recorded in the trace
    header, but nothing consults the policy. A single application never has more than
    one pending request per link, so there is no order to decide, and the trace is the
    same as with `native` apart from that label. Policies take effect under
    [contention](contention.md), [concurrent tenancy](tenancy.md), and
    `qnetbench score`.

## Built-in policies

```python
from qnetbench.policies import available_policies
available_policies()
# ['edf', 'fidelity_aware', 'fidelity_first', 'fifo', 'max_matching', 'shortest_path']
```

### Queue-ordering policies (single link, star switch, and multi-hop)

| Policy | Orders by | Favours | At the expense of |
|---|---|---|---|
| `fifo` | request time | nothing in particular; the common default | everything equally |
| `fidelity_first` | highest `min_fidelity` first | fidelity-thresholded workloads (QKD, CHSH) | deadline-critical ones |
| `edf` | earliest effective deadline first | deadline-critical workloads (distributed gates, QPV) | steady rate-hungry ones |

A request's **effective deadline** is its absolute `deadline` if it has one,
otherwise `request_time + latency_budget`, otherwise `+inf`. That lets EDF order a
queue mixing hard deadlines, soft budgets, and best-effort demand.

All three queue-ordering policies also work unchanged on multi-hop topologies: when a
policy does not implement `route()` or `select()`, `NetworkServer` routes each
request along the fewest-hop free path in `order()` priority order.

### Multi-hop routing and matching policies

| Policy | Hook | Strategy |
|---|---|---|
| `shortest_path` | `route()` | Fewest-hop free path in FIFO order (tie-broken lexicographically). |
| `fidelity_aware` | `route()` | Picks the free simple path with the highest predicted swapped end-to-end fidelity (respecting `min_fidelity` and bounded detour/path caps). |
| `max_matching` | `select()` | Selects a maximum-cardinality edge-disjoint batch of simultaneous paths (preferring shorter paths to maximize concurrent packing). |

## The policy seam

### 1. Ordering (`order`)

Every policy implements `name` and `order(pending, now)`:

```python
from qnetbench.policies import PendingRequest

class Policy(Protocol):
    name: str
    def order(self, pending: list[PendingRequest], now: SimTime) -> list[int]:
        """Return the req_ids of `pending`, most-urgent first."""
```

Each `PendingRequest` carries `req_id`, `src`, `dst`, `n`, `tenant`, the
[`Demand`](metrics.md#the-demand-contract) contract, and `request_time`, plus
`effective_deadline()`. The contract is the only thing a policy gets to reason about —
which is deliberate, and is why `Demand` is declarative.

Always break ties deterministically (`request_time`, then `req_id`, as all built-ins
do) — a non-deterministic policy breaks reproducibility.

### 2. Optional stateful hooks (`reset`, `on_delivery`)

A policy that tracks history (such as time since a tenant was last served) can define
two optional methods called by `qnetbench.tenancy`:

- `reset()` runs before each concurrent run, because registered policy objects are
  reused across runs.
- `on_delivery(request, fidelity, at)` runs for each delivered pair, with `request.tenant`
  identifying the tenant.

```python
class LongestUnserved:
    name = "longest_unserved"

    def reset(self):
        self.last = {}

    def on_delivery(self, request, fidelity, at):
        self.last[request.tenant] = at

    def order(self, pending, now):
        ranked = sorted(
            pending,
            key=lambda p: (-(now - self.last.get(p.tenant, 0.0)), p.request_time, p.req_id),
        )
        return [p.req_id for p in ranked]
```

### 3. Optional multi-hop hooks (`route`, `select`)

On a multi-hop `Topology` (`NetworkServer`), a policy may additionally define either:

- **`route(request, topology, free_edges, now) -> Path | None`**: choose one node-list
  path (`[src, ..., dst]`) using only edges in `free_edges` (or `None` to defer).
  `NetworkServer` walks requests in `order()` priority order and reserves each chosen
  path's edges.
- **`select(pending, topology, free_edges, now) -> list[tuple[int, Path]]`**: jointly
  select a batch of `(req_id, path)` assignments with mutually edge-disjoint paths
  drawn from `free_edges` (used by `MaxEdgeDisjointRouting`).

`NetworkServer` validates every returned path (endpoints, topology membership,
edge-disjointness, and availability in `free_edges`) and raises `ValueError` on
malformed selections rather than silently over-subscribing links.

## Writing and registering your own policy

Anything with `name` and `order` satisfies `Policy` with no base class required:

```python
from qnetbench.policies import register_policy

class PriorityWeighted:
    name = "priority"

    def order(self, pending, now):
        ranked = sorted(pending, key=lambda p: (-p.demand.priority, p.request_time, p.req_id))
        return [p.req_id for p in ranked]

register_policy(PriorityWeighted())
```

## Scoring a policy on the canonical scenarios

Use `qnetbench score` to evaluate any built-in or external policy (`module.path:Object`,
instance or zero-arg class) on the five canonical multi-tenant scenarios
(`deadline_heavy`, `fidelity_heavy`, `verifiers`, `gates`, `switch`) alongside the
built-in baselines:

```bash
qnetbench score --policy mypkg.sched:MyPolicy
qnetbench score --policy mypkg.sched:MyPolicy --scenario verifiers --scenario switch --seeds 16
qnetbench score --policy mypkg.sched:MyPolicy --no-baselines --json
```

From Python, `qnetbench.scenarios` exposes `available_scenarios()`, `load_policy()`,
`score_policy()`, `score_policies()`, and `render_scores()`.

## API

- [`Policy`, `PendingRequest`, `Path`, `Fifo`, `FidelityFirst`, `Edf`, `ShortestPathRouting`, `FidelityAwareRouting`, `MaxEdgeDisjointRouting`, `register_policy`](../reference/policies.md)
- [`qnetbench.scenarios`](../reference/scenarios.md)
