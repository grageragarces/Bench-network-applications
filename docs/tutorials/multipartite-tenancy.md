# Tutorial: Multipartite & open-loop contention on multi-hop networks

In `qnetbench`, multi-tenant contention is not limited to 2-party fixed-round apps on
a single link. With `run_tenants(..., topology=..., placement=...)`, 3-, 4-, and
5-party protocols share physical links with 2-party protocols over `chain`, `ring`,
`grid`, `dumbbell`, or arbitrary `graph` topologies — under real held-qubit memory
decoherence and swap-announcement delays.

This tutorial builds a mixed 4-tenant workload on a 4-node ring combining four
distinct demand classes:

- **`ghz_magnetometry`** (4-party multipartite GHZ sensing, `{role: node}` placement)
- **`streaming_qkd`** (open-loop time-windowed QKD — stays active for the entire window)
- **`quantum_vlbi`** (Poisson sky-photon interferometry with hard simultaneity deadlines)
- **`nested_purification`** (adaptive 2-level DEJMPS recurrence with held-qubit storage)

## 1. Define the physical topology and mixed placement

Two-role tenants accept either `(u, v)` or `{role: node}`; tenants with more than two
roles must provide a `{role: node}` dictionary covering every role of the application:

```python
from qnetbench.tenancy import (
    ExecutionModel,
    TenantSpec,
    application_utility,
    contract_satisfaction,
    run_tenants,
)
from qnetbench.topology import LinkModel, ring

link = LinkModel(attempt_latency=1 / 160, link_fidelity=0.99, fidelity_std=0.0)
topo = ring(4, link=link)  # nodes: n0, n1, n2, n3

tenants = [
    TenantSpec("mag", "ghz_magnetometry", {"rounds": 24}),
    TenantSpec("sqkd", "streaming_qkd", {"duration_s": 0.4}),
    TenantSpec("vlbi", "quantum_vlbi", {"photons": 24, "simultaneity_window": 0.03}),
    TenantSpec("pur", "nested_purification", {"levels": 2, "target_units": 8, "control_rounds": 0}),
]

placement = {
    "mag": {"hub": "n0", "sensor1": "n1", "sensor2": "n2", "sensor3": "n3"},
    "sqkd": ("n0", "n2"),
    "vlbi": ("n1", "n3"),
    "pur": ("n0", "n1"),
}
```

## 2. Compare scheduling and routing policies under held-qubit decay

Run the exact same workload under four built-in policies (`fifo`, `edf`,
`fidelity_aware`, `max_matching`) with physical held-qubit dephasing
(`coherence_time=0.08` s):

```python
for policy in ("fifo", "edf", "fidelity_aware", "max_matching"):
    run = run_tenants(
        tenants,
        arbitration=f"policy:{policy}",
        seed=0,
        link=link,
        classical_latency=1e-3,
        coherence_time=0.08,
        model=ExecutionModel(
            arrivals="closed_loop",
            aging="held_qubits",
            memory_noise="dephasing",
            missed_deadline="serve_late",
        ),
        topology=topo,
        placement=placement,
    )
    summary = ", ".join(
        f"{name}={application_utility(trace):.3f} (sat {contract_satisfaction(trace):.2f})"
        for name, trace in run.traces.items()
    )
    print(f"{policy:15s} | {summary}")
```

Notice what happens under the hood:

- When `mag`'s `hub` (`n0`) requests a pair with `sensor2` (`n2`), `NetworkServer`
  routes across 2 hops (`n0`–`n1`–`n2` or `n0`–`n3`–`n2`), contending directly with
  `sqkd` and `pur` on the shared physical edges.
- `mag` holds its first two GHZ legs in quantum memory while the third leg is swapped
  and announced, and `pur` holds surviving level-1 pairs while their sibling level-1
  subtrees are purified — so `coherence_time` directly reaches both tenants' utilities.
- `vlbi` enforces its `simultaneity_window` deadline on every Poisson photon arrival,
  highlighting the trade-off between `edf` and `max_matching`.

## 3. Eliminate early-finishing bias with `streaming_qkd`

With fixed-round tenants, faster tenants finish early and drop out of the load mid-run.
Pairing two `streaming_qkd` tenants with identical `duration_s` keeps both active across
the entire observation window so you can read steady-state `key_rate_hz` directly from
each tenant's `AppOutcomeEvent` payload:

```python
from qnetbench.trace.events import AppOutcomeEvent

steady = run_tenants(
    [
        TenantSpec("gold", "streaming_qkd", {"duration_s": 1.0}, demand_override={"min_fidelity": 0.95}),
        TenantSpec("silver", "streaming_qkd", {"duration_s": 1.0}, demand_override={"min_fidelity": 0.85}),
    ],
    arbitration="policy:fidelity_first",
    seed=0,
    link=link,
    classical_latency=1e-3,
    model=ExecutionModel(arrivals="closed_loop", aging="none"),
)

for name, trace in steady.traces.items():
    outcome = next(e for e in trace if isinstance(e, AppOutcomeEvent) and e.role == "alice")
    print(
        name,
        "end_t=", round(trace[-1].t, 3),
        "rounds=", outcome.payload["rounds"],
        "key_rate_hz=", round(float(outcome.payload["key_rate_hz"]), 1),
    )
```

## 4. Save traces and manifest for external analysis

Every `TenantsRun` exports one standard schema-valid JSONL trace per tenant plus a
`manifest.json` recording the topology, mixed tuple/`{role: node}` placement,
execution model, and seed:

```python
import json
from pathlib import Path

out_dir = Path("runs/ring4_mixed")
run.write(out_dir)

manifest = json.loads((out_dir / "manifest.json").read_text())
print("topology:", manifest["topology"])
print("placement:", manifest["placement"])
```

## Next

- Learn how to design a custom router for these topologies in
  [Write, route, and score a custom policy](custom-policy-and-routing.md).
- Explore `grid`, `dumbbell`, and custom `graph` builders in
  [Topologies and links](../guide/topologies.md).
