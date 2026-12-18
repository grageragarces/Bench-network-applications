# Topologies and links

A `Topology` is named nodes plus a `LinkModel` per undirected edge. It is what the
backends draw entanglement from, and it is where the link physics and network graph
structure live.

## The default

If you pass no topology to `run_once`, the harness builds one from the application's roles:

- **two roles** → a direct link (`line2`), with the nodes named after the roles;
- **three or more** → a star with `roles()[0]` as the hub, so a multipartite
  protocol fuses the hub's bipartite pairs into a shared GHZ state (or routes
  single qubits through the hub).

Roles map to nodes *by name* in `run_once`, so a custom topology passed there must
contain a node for every role — otherwise the run raises `ValueError: topology ... is
missing nodes for roles [...]`. In multi-tenant runs (`run_tenants`), `placement` maps
each tenant's roles onto arbitrary physical nodes of the topology.

## The link model

```python
from qnetbench.topology import LinkModel

LinkModel(
    attempt_latency=1e-3,   # mean seconds to deliver one pair
    link_fidelity=0.95,     # mean delivered fidelity to |Φ+>
    fidelity_std=0.01,      # spread on that fidelity
    noise="depolarizing",   # "depolarizing" (Werner), "dephasing" (Φ-), or "bit_flip" (Ψ+)
)
```

All four fields have defaults, so `LinkModel()` is a usable 0.95-fidelity, 1 ms
Werner link. Setting `fidelity_std=0.0` gives a deterministic link, which is what you
want when sweeping fidelity — otherwise you are measuring the spread as well as the
mean.

The `noise` field controls the Bell-diagonal error shape at a fixed fidelity:

- `"depolarizing"` (default) distributes the error uniformly across $|\Psi^+\rangle$,
  $|\Phi^-\rangle$, and $|\Psi^-\rangle$ (a Werner state).
- `"dephasing"` places all error on $|\Phi^-\rangle$ (pure phase flips).
- `"bit_flip"` places all error on $|\Psi^+\rangle$ (pure bit flips).

From the CLI, pass `--link-noise depolarizing|dephasing|bit_flip` to `qnetbench run`.

## Built-in topology builders

| Builder | Graph | Node naming | Typical use |
|---|---|---|---|
| `line2(a, b)` | 2-node direct link | `a`, `b` (`alice`, `bob`) | single-link runs & sweeps |
| `star(hub, leaves)` | hub-and-spoke star | `hub` + `leaves` | multipartite single-app runs & star switches |
| `chain(n)` | $n$-node repeater line | `n0` … `n{n-1}` | $k$-hop entanglement swapping |
| `ring(n)` | $n$-node cycle | `n0` … `n{n-1}` | two-path routing & multipartite rings |
| `grid(rows, cols)` | 2D Manhattan mesh | `r{i}c{j}` | multi-path contention & edge-disjoint matching |
| `dumbbell(left, right)` | two stars joined by a bridge (`h0`–`h1`) | `l*`, `h0`, `h1`, `r*` | bottleneck-bridge scheduling |
| `graph(name, edges)` | arbitrary heterogeneous graph | user-chosen | custom asymmetric topologies |

```python
from qnetbench.topology import LinkModel, chain, dumbbell, graph, grid, line2, ring, star

link = LinkModel(link_fidelity=0.98, attempt_latency=1e-3, fidelity_std=0.0)

line = chain(4, link=link)              # n0 - n1 - n2 - n3
cycle = ring(4, link=link)              # n0 - n1 - n2 - n3 - n0
mesh = grid(2, 3, link=link)            # r0c0 .. r1c2
bridge = dumbbell(2, 2, link=link)      # l0,l1 - h0 - h1 - r0,r1

# Heterogeneous graph with per-edge link models:
asymmetric = graph(
    "asymmetric-ring",
    [
        ("n0", "n1", LinkModel(link_fidelity=0.99, attempt_latency=1e-3)),
        ("n1", "n2", LinkModel(link_fidelity=0.99, attempt_latency=1e-3)),
        ("n0", "n2", LinkModel(link_fidelity=0.88, attempt_latency=1e-3)),
    ],
)
```

Edges are keyed by `frozenset`, so they are undirected and order does not matter.
`topo.link(a, b)` retrieves one, raising a clear `KeyError` naming the topology if
the edge does not exist.

## Path-finding helpers

Every `Topology` provides deterministic path helpers used by multi-hop routing
policies and `NetworkServer`:

```python
asymmetric.neighbors("n0")                        # ('n1', 'n2')
asymmetric.shortest_path("n0", "n2")              # ['n0', 'n2']
asymmetric.all_simple_paths("n0", "n2", max_hops=3, max_paths=16)
```

`shortest_path` breaks ties lexicographically, and `all_simple_paths` enumerates
paths in increasing hop-length order (iterative deepening) with optional `max_hops`
and `max_paths` caps so large meshes stay fast.

## Multi-hop execution

Pass any `Topology` together with a `placement` map to `run_tenants(...)` to execute
concurrent 2-party or multipartite applications over a multi-hop network with
`NetworkServer` (which generates elementary links along the policy-chosen path,
composes their Bell-diagonal states via $k$-hop entanglement swapping, models hub
waiting decay, and charges classical swap-announcement latency). See
[Concurrent & multipartite tenancy](tenancy.md) and
[Arbitration and routing](policies.md).

## Sweeping the link

This is the pattern behind the fidelity-sensitivity curves — hold everything else
fixed, vary one link parameter, average over seeds:

```python
from qnetbench.harness import run_once
from qnetbench.metrics import compute_report
from qnetbench.topology import LinkModel, line2

def utility(app: str, fidelity: float, seeds: range = range(16)) -> float:
    topo = line2(link=LinkModel(attempt_latency=1e-3, link_fidelity=fidelity, fidelity_std=0.0))
    reports = [compute_report(run_once(app, seed=s, topology=topo)) for s in seeds]
    return sum(r.app_utility for r in reports) / len(reports)

for f in (0.70, 0.80, 0.90, 0.95, 1.0):
    print(f, round(utility("qkd", f), 3))
```

[`qnetbench.characterize`](characterization.md) does exactly this, with bisection
refinement around the crossing point and per-seed error reporting — use it rather
than rolling your own if you want the published numbers.

## API

[`LinkModel`, `Topology`, `line2`, `star`, `chain`, `ring`, `grid`, `dumbbell`, `graph`](../reference/topology.md).
