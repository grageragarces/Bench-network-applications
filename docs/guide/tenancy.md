# Concurrent & multipartite tenancy

[`qnetbench.contention`](contention.md) models multi-tenant scheduling as a fast
queueing abstraction. [`qnetbench.tenancy`](../reference/tenancy.md) actually runs the
applications together on one discrete-event engine and measures real contract
satisfaction and application utility — on a single shared link, a star switch, or an
arbitrary multi-hop `Topology` with both 2-party and multipartite (`>2`-role) tenants.

## Execution modes

`run_tenants` supports three network topologies, selected by `placement` and `topology`:

| Mode | Arguments | Server | Supported tenants |
|---|---|---|---|
| **Single shared link** | `placement=None`, `topology=None` | `LinkServer` | 2-role apps |
| **Star switch** | `placement={name: (leaf_a, leaf_b)}`, `topology=None` | `SwitchServer` | 2-role apps |
| **Multi-hop network** | `topology=topo`, `placement={name: (u, v) \| {role: node}}` | `NetworkServer` | **2-role and multipartite (3-, 4-, 5-role) apps** |

## Single-link and star-switch runs

```python
from qnetbench.tenancy import (
    ExecutionModel,
    TenantSpec,
    application_utility,
    contract_satisfaction,
    run_tenants,
)
from qnetbench.topology import LinkModel

tenants = [
    TenantSpec("pv", "position_verification", {"rounds": 64}),
    TenantSpec("qkd", "qkd", {"rounds": 128}),
]

# Shared single link:
single = run_tenants(
    tenants,
    arbitration="policy:edf",
    seed=0,
    link=LinkModel(attempt_latency=1 / 160, link_fidelity=0.99, fidelity_std=0.0),
    classical_latency=1e-3,
    coherence_time=0.25,
    model=ExecutionModel(arrivals="closed_loop"),
)

# Four-leaf star switch (each leaf has its own link to a swapping hub):
star_run = run_tenants(
    tenants,
    arbitration="policy:edf",
    seed=0,
    link=LinkModel(attempt_latency=1 / 160, link_fidelity=0.99, fidelity_std=0.0),
    classical_latency=1e-3,
    placement={"pv": ("L1", "L2"), "qkd": ("L2", "L3")},
    model=ExecutionModel(arrivals="closed_loop"),
)

for name, trace in star_run.traces.items():
    print(name, "utility=", round(application_utility(trace), 3),
          "sat=", round(contract_satisfaction(trace), 3))
```

## Multi-hop and multipartite concurrent tenancy

Pass any [`Topology`](topologies.md) (`chain`, `ring`, `grid`, `dumbbell`, or `graph`)
together with `placement`. Two-role tenants may be placed as `(u, v)` or `{role: node}`;
multipartite tenants (`conference_key`, `anonymous_transmission`, `byzantine_agreement`,
`secret_sharing`, `quantum_digital_signatures`, `star_switch_routing`, etc.) map every
application role onto a distinct physical node via `{role: node}`:

```python
from qnetbench.tenancy import ExecutionModel, TenantSpec, application_utility, run_tenants
from qnetbench.topology import LinkModel, ring

topo = ring(4, link=LinkModel(attempt_latency=1 / 160, link_fidelity=0.99, fidelity_std=0.0))

run = run_tenants(
    [
        TenantSpec("ck", "conference_key", {"rounds": 16}),
        TenantSpec("gate", "distributed_gate", {"reps": 16}),
        TenantSpec("qkd", "qkd", {"rounds": 32}),
    ],
    arbitration="policy:fidelity_aware",
    seed=0,
    link=LinkModel(attempt_latency=1 / 160, link_fidelity=0.99, fidelity_std=0.0),
    classical_latency=1e-3,
    coherence_time=0.1,
    model=ExecutionModel(arrivals="closed_loop", aging="held_qubits"),
    topology=topo,
    placement={
        "ck": {"hub": "n0", "leaf1": "n1", "leaf2": "n2", "leaf3": "n3"},
        "gate": ("n0", "n2"),
        "qkd": ("n1", "n3"),
    },
)

for name, trace in run.traces.items():
    print(name, round(application_utility(trace), 3))
```

When a multipartite tenant's role `src` requests entanglement with role `dst`,
`NetworkServer` resolves the physical endpoints `(placement[tenant][src], placement[tenant][dst])`,
routes and swaps across the shared physical edges alongside all other tenants, composes
Bell-diagonal states along the path, and applies hub-waiting and held-qubit memory decay.

## Controlling the execution model

`ExecutionModel` makes every modelling assumption explicit:

| Field | Default | Alternatives | Meaning |
|---|---|---|---|
| `arrivals` | `"paced"` | `"closed_loop"` | pace requests against `TenantSpec.arrivals`, or run closed-loop immediately |
| `aging` | `"held_qubits"` | `"queue_wait"`, `"none"` | physical decoherence on stored qubits, queue-wait fidelity formula, or none |
| `memory_noise` | `"dephasing"` | `"depolarizing"` | noise channel applied to held qubits |
| `missed_deadline` | `"serve_late"` | `"drop"` | serve late with violation, or drop and deliver a maximally mixed pair |
| `service_unit` | `"pair"` | `"request"` | re-arbitrate after every pair, or hold the link for an entire multi-pair batch |
| `service` | `"on_demand"` | `"ticks"`, `"free_running"` | single-link generation mode (star-switch & multi-hop use `"on_demand"`) |

`AS_QUEUE_MODEL` configures `ExecutionModel` to mirror the queueing model's assumptions
so you can measure the exact gap between queueing predictions and executed protocols.

## Saving multi-tenant runs

`TenantsRun.write(out_dir)` writes one standard JSONL trace per tenant (`<name>.jsonl`)
plus a `manifest.json` recording the topology, placement (tuples and `{role: node}`
dicts), policy, link model, execution model, and seed:

```python
from pathlib import Path

run.write(Path("out/ring_experiment"))
```

## Canonical scheduling scenarios

To benchmark a policy reproducibly against the built-in baselines across all five
canonical scenarios (`deadline_heavy`, `fidelity_heavy`, `verifiers`, `gates`, `switch`),
use `qnetbench score` or `qnetbench.scenarios`:

```bash
qnetbench score --policy mypkg.sched:MyPolicy --seeds 16
```

## API

- [`run_tenants`, `TenantSpec`, `TenantsRun`, `ExecutionModel`, `AS_QUEUE_MODEL`, `contract_satisfaction`, `application_utility`](../reference/tenancy.md)
- [`qnetbench.scenarios`](../reference/scenarios.md)
