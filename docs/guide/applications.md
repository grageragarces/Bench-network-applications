# Applications

An application is a protocol written once against the [portable
API](../reference/api.md) — a `name`, a list of `roles()`, and a `run(host, role,
cfg)` method the harness calls once per role, concurrently. It never imports a
simulator, so it runs unchanged on every [backend](backends.md).

The suite follows the SPEC / MQT Bench model: a **curated core** of distinct
protocols for coverage, and a **generator** for quantity.

```bash
qnetbench list          # the 27 core protocols + 6 policies + 5 scenarios
qnetbench list --all    # the 76-entry catalog
qnetbench run <name>    # any entry from either
```

| Layer | Count | What it is |
|---|---|---|
| Core protocols | **27** | hand-written protocols spanning every demand class; CI, the reference corpus and the cross-backend equivalence suite all iterate these |
| Runnable catalog | **76** | the core plus 39 generated distributed-circuit instances and 10 contributed protocols |
| Generatable | unbounded | any circuit family × size × partition, or any Qiskit / MQT Bench circuit |

## The core

Chosen so that the demand classes — steady and rate-hungry, bursty and
latency-coupled, deadline-critical, multipartite, prepare-and-measure — are each
represented by a real protocol rather than a parameter setting.

### Key distribution

| App | Protocol | Demand signature |
|---|---|---|
| `qkd` | entanglement-based key distribution (E91/BBM92) | steady, rate-hungry, fidelity-thresholded |
| `bb84` | prepare-and-measure BB84 | single-qubit **transmission**, no shared pairs |
| `b92` | B92, two non-orthogonal states | transmission, lower sifting yield |
| `six_state` | six-state QKD, three bases | transmission, higher QBER tolerance, lowest yield |
| `multihop_qkd` | QKD over a repeater chain | multi-hop **and** steady; QBER compounds over both hops |
| `chsh` | device-independent QKD via a CHSH test | correlation-quality-sensitive |

### Computation

| App | Protocol | Demand signature |
|---|---|---|
| `bqc` | universal blind quantum computation | bursty, latency-coupled, classical-heavy, high fidelity |
| `verified_bqc` | trap-based verified BQC | BQC plus trap overhead; accept/reject verification |
| `distributed_gate` | teleported CNOT between nodes | deadline-critical, staleness-intolerant |
| `distilled_gate` | distil, then consume, a distributed gate | **mixed criticality** — the only app emitting both best-effort and deadline demand |
| `dqc_ghz4`, `dqc_qft4`, `dqc_random4` | distributed circuits | demand **derived from a real circuit**: bursty and deadline-critical, shaped by the circuit |

### Transport and supply

| App | Protocol | Demand signature |
|---|---|---|
| `teleportation` | state teleportation | steady, latency-coupled, high fidelity |
| `heralded_teleport` | teleportation over a probabilistic BSM | **on/off duty cycle** — the only super-Poissonian app (Fano 2.20), geometric retry bursts |
| `entanglement_swap` | swapping on a repeater line | multi-hop; two elementary pairs per end-to-end unit |
| `distillation` | BBPSSW/DEJMPS distillation | **produces** entanglement — rate-hungry, deliberately *low* `min_fidelity`, staleness-critical |
| `shared_randomness` | shared randomness from measured pairs | steady, rate-hungry, `purpose="measure"` |

### Multiparty and security

| App | Protocol | Demand signature |
|---|---|---|
| `anonymous_transmission` | multipartite broadcast (GHZ) | 3-party GHZ demand |
| `byzantine_agreement` | detectable broadcast / Byzantine agreement | 3-party GHZ, bursty, consensus |
| `secret_sharing` | (n,n) quantum secret sharing | multipartite, threshold reconstruction |
| `threshold_secret_sharing` | ((3,5)) threshold QSS, five-qubit code | 5-party transmission; any 3 reconstruct, any 2 learn nothing |
| `conference_key` | 4-party conference key agreement | 4-party GHZ, highly fidelity-demanding |
| `leader_election` | fair leader election | 5-party — the highest party count and the most fidelity-demanding app |
| `oblivious_transfer` | 1-out-of-2 quantum OT (BBCS) | transmission; the lowest classical coupling in the suite |
| `position_verification` | quantum position verification | deadline set by **physics** — a late pair is insecure, not slow |
| `clock_sync` | sensing via entanglement phase estimation | steady, correlation-quality-sensitive |

The measured signature for each of these is in [Characterization](characterization.md);
the demand classes are not claims, they are the output of `qnetbench characterize`.

## Contributed protocols

Hand-written protocols that live in the catalog rather than the core: runnable by
name and run by the full-catalog CI test, but not part of the published reference
corpus. Promoting one to the core is a move into `_CORE` and a corpus regeneration.

| App | Protocol | Demand signature |
|---|---|---|
| `tie_audit` | verified, entanglement-steered audit of sign consistency (the TieAudit task of [arXiv:2606.20344](https://arxiv.org/abs/2606.20344)) | **n pairs consumed jointly** per copy, so the value decays like $F^n$; strictly one-way classical traffic and no feed-forward; hidden test copies verify an untrusted source |
| `star_switch_routing` | 5-node star-switch multipartite routing (`hub` + 4 two-qubit leaves via an 8-qubit CSS MDS state) | **multi-qubit bursts per leaf** (2 EPR pairs/leaf, 8 pairs/round), hub-side CSS state teleportation, and dynamic simultaneous two-pair extraction via local Pauli measurements |
| `distributed_syndrome` | distributed QEC weight-4 boundary stabilizer extraction (`[[4,2,2]]` patch across `alice` and `bob`) | **cycle-locked 2-pair bursts** with hard per-cycle deadlines (`basis="both"`, `"z"`, or `"x"`), strict staleness, and sensitivity to link noise and held-qubit data decoherence |
| `mdi_qkd` | 3-party measurement-device-independent QKD (`alice` and `bob` transmit BB84 states into untrusted BSM relay `charlie`) | **convergent multi-sender `qsend`** (`scores=False` on untrusted `charlie`), relay classical broadcast, and steep QBER collapse |
| `quantum_money` | 3-party Wiesner conjugate-coding tokens (`bank` → `holder` → `verifier`) with explicit `hold_time` | **intentional long-lived quantum memory storage** (`host.sleep(hold_time)`) plus two-hop single-qubit transmission (`qsend`), directly probing held-qubit decoherence |
| `quantum_digital_signatures` | 3-party quantum digital signatures (`signer`, `recipient`, `forwarder`) | **extreme classical-communication coupling** (5.50 msgs/pair, 10.50 B/pair) across multi-phase signature verification and forwarding |
| `streaming_qkd` | open-loop time-windowed E91/BBM92 QKD over a fixed simulated `duration_s` (with optional `target_rate_hz` pacing) | **steady-state time-windowed demand** eliminating early-finishing bias in multi-tenant contention; fidelity-thresholded (collapses above 11% QBER) |
| `ghz_magnetometry` | 4-party Heisenberg-scaled GHZ phase estimation (`hub` + 3 sensors) | **multipartite sensing** (3 EPR pairs fused/probe, $X^{\otimes 4}$ parity readout) with steep fidelity and held-qubit dephasing sensitivity |
| `quantum_vlbi` | entanglement-assisted long-baseline interferometry (Gottesman-Jennewein-Croke) | **Poisson-triggered sky photons** with hard simultaneity deadlines (`deadline = 1.00`), extracting complex fringe visibility $V e^{i\phi}$ |
| `nested_purification` | adaptive $k$-level nested DEJMPS entanglement recurrence with retry-on-failure | **state-dependent adaptive burstiness** (raw pair count grows dynamically on heralding failures) and strong held-qubit memory pressure on surviving intermediate pairs |

`tie_audit` is a verified protocol whose classical traffic runs one way. Alice holds
a sign per slot, Bob a matching of the slots, and Bob wants the fraction `f` of
matched pairs whose signs disagree. Each copy steers Bob's half of n pairs with
Alice's signs and sends n bits one way; a fresh random affine relabelling and
Clifford phase pad, shared in advance, turns any noise into one attenuation η.
Hidden test copies measure η on the very pairs the source delivered, which yields a
confidence interval for `f` that holds against any source. Utility is the share of
[0, 1] the interval rules out (zero if it misses `f`).

```bash
qnetbench run tie_audit       # P = 8 slots, 256 copies of 3 pairs each
```

The instance and budget are run configuration, set from Python:

```python
from qnetbench.harness.runner import run_once

run_once("tie_audit", seed=0, cfg={"copies": 1024, "n": 4})  # tighter, on 16 slots
```

Its reference characterization: F½util 0.72 ± 0.04, stale½ 0.48 ms, 0.34
messages per pair, Fano factor 0.33 (regular bursts of n pairs), no deadlines.

`star_switch_routing` models a central star switch (`hub`) serving four two-qubit
end-nodes (`leaf0`–`leaf3`). Each round, the hub prepares an 8-qubit CSS multipartite
resource state (the binary lift of the $[4, 2, 3]_4$ MDS code over $\mathbb{F}_4$) and
teleports two qubits to each leaf (8 elementary EPR pairs per round, bounded to at most
10 live qubits for fast statevector simulation). Once distributed, a uniformly random
perfect matching $M \in \{\{(0,1),(2,3)\}, \{(0,2),(1,3)\}, \{(0,3),(1,2)\}\}$ is
revealed: each leaf performs a single local Pauli measurement ($X$ or $Z$) to carve out
two *simultaneous* point-to-point Bell pairs covering all four leaves without further
quantum communication. Both extracted pairs are verified in a randomly chosen Pauli
basis ($Z\otimes Z$ or $X\otimes X$) using the exact classical Pauli-frame parity from
the four routing measurements; utility is the fraction of rounds in which *both* pairs
verify.

```bash
qnetbench run star_switch_routing                     # 32 rounds on reference backend
qnetbench run star_switch_routing --backend sequence  # run on SeQUeNCe
qnetbench run star_switch_routing --backend netsquid  # run on NetSquid
qnetbench characterize star_switch_routing            # demand signature & curves
```

Configure the round count or link model from Python:

```python
from qnetbench.apps import StarSwitchRouting
from qnetbench.harness.runner import run_once
from qnetbench.metrics import compute_report
from qnetbench.topology import LinkModel, default_topology

topo = default_topology(
    StarSwitchRouting().roles(),
    link=LinkModel(link_fidelity=0.98, fidelity_std=0.0),
)
events = run_once("star_switch_routing", backend="reference", topology=topo, cfg={"rounds": 64}, seed=0)
print(compute_report(events).app_utility)
```

Its reference characterization: 5 parties, F½util 0.878 ± 0.028, stale½ 0.296 ± 0.073 ms,
1.52 messages per pair, Fano factor 0.60 (multi-qubit bursts per leaf), no deadlines.

`distributed_syndrome` models distributed fault tolerance across two QPUs (`alice`, `bob`),
each holding two data qubits of a `[[4,2,2]]` boundary patch ($Z^{\otimes 4}$ and
$X^{\otimes 4}$). Each cycle injects known single-qubit Pauli errors, requests a burst of
2 EPR ancilla pairs (in default `basis="both"`) under a hard cycle deadline, extracts both
commuting syndromes, and compares against the true syndrome (utility = 1.0 noiselessly;
analytically $((1 + 2F)/3)^2$ for Werner pairs of fidelity $F$).

`mdi_qkd` implements 3-party measurement-device-independent QKD where `alice` and `bob`
both send random BB84 qubits (`qsend`) to an untrusted central relay `charlie` (`scores=False`),
who performs a Bell-state measurement and broadcasts the 2-bit outcome so `alice` and `bob`
post-select matching bases and compute secure key fraction (collapsing to 0 above 11% QBER).

`quantum_money` models 3-party Wiesner conjugate-coding tokens (`bank` → `holder` →
`verifier`): `bank` mints $m$-qubit tokens via `qsend`, `holder` stores them in quantum
memory for a configurable `hold_time` (`host.sleep(hold_time)`), and forwards them to
`verifier` who checks against `bank`'s secret record. Utility is the token acceptance rate,
directly probing held-qubit memory decay independent of link queueing.

`quantum_digital_signatures` models 3-party QDS (`signer`, `recipient`, `forwarder`) over
EPR pairs with multi-phase classical verification and forwarding exchanges, reaching
5.50 classical messages/pair (10.50 bytes/pair) — the highest classical coupling in the suite.

`streaming_qkd` runs entanglement-based QKD continuously over a fixed simulated window
`duration_s` (default `0.25` s, with optional `target_rate_hz` pacing and `max_rounds` cap)
before reconciling bases and estimating QBER. In `run_tenants`, co-running tenants with the
same `duration_s` stay active across the entire window, eliminating early-finishing load
shifts; `payload` reports both `rounds` and steady-state `key_rate_hz`.

`ghz_magnetometry` fuses three elementary EPR pairs on a 4-node star into a 4-party GHZ
state across `hub` and `sensor1`–`sensor3`. Every sensor applies local phase $R_Z(\theta)$
and measures in $X$, amplifying the collective fringe to $\langle X^{\otimes 4}\rangle = \cos(4\theta)$
and exposing sharp sensitivity to both link infidelity and held-qubit memory dephasing.

`quantum_vlbi` models two telescopes (`alice`, `bob`) capturing sparse Poisson-arriving sky
photons under hard `simultaneity_window` deadlines (`deadline` + `staleness_tolerance`),
interfering alternating $X\otimes X$ and $X\otimes Y$ quadratures to reconstruct complex
baseline visibility $V e^{i\phi}$ and combining capture rate, visibility, and phase accuracy.

`nested_purification` runs recursive $k$-level DEJMPS entanglement recurrence (default
`levels=2`) with adaptive retry-on-failure up to `max_raw_per_unit`. Surviving level-$(k-1)$
pairs remain stored in quantum memory while their sibling subtrees are generated and purified,
producing state-dependent burstiness and lifting noisy Werner fidelity strictly beyond
single-round `distillation` (pure Clifford; runs on `reference`, `stabilizer`, and `sequence`).

## The generated catalog

The 39 generated entries are `DQC` over the built-in circuit families at sizes 4–10:

```text
dqc_ghz4 … dqc_ghz10          dqc_qft4 … dqc_qft10
dqc_random4 … dqc_random10    dqc_graph4 … dqc_graph10
dqc_iqp4 … dqc_iqp10          dqc_hea4 … dqc_hea10
```

Six families × seven sizes = 42, of which three (`dqc_ghz4`, `dqc_qft4`,
`dqc_random4`) are also in the core. With the 27 core protocols and 10 contributed
protocols, that makes 76 catalog entries. Each is runnable by name with no extra setup:

```bash
qnetbench run dqc_iqp8
qnetbench run dqc_hea10 --arbitration policy:edf
qnetbench run dqc_ghz10 --backend stabilizer
```

Beyond the catalog the generator is unbounded — see [Circuits](circuits.md) and the
[circuit-loading tutorial](../tutorials/distributed-circuits.md).

## Resolving applications in Python

```python
from qnetbench.apps import available_apps, catalog_apps, get_app, register_app

available_apps()          # the 27 core names
catalog_apps()            # all 76
app = get_app("bqc")      # the Application instance
app.name, app.roles()     # ('bqc', ['alice', 'bob'])
```

`register_app(app)` adds an instance you built at runtime to the catalog so that
`run_once`, `characterize_app` and the rest can resolve it by name.

## Roles and nodes

Roles are mapped onto nodes of the same name. The harness picks a default topology
from the role count — a direct link for two roles, a star with `roles()[0]` as the
hub for more — so a multipartite protocol fuses the hub's bipartite pairs into a
shared GHZ state. Override with `topology=`; see [Topologies and links](topologies.md).

## Adding your own

One file against the API, then one line in the registry. The complete worked
example — a `Ping` application that runs on every backend — is in
[Extending the suite](../adopting.md).
