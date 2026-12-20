# `qnetbench.backends`

The reference execution engine, optional Stim Clifford/stabilizer backend,
multi-tenant servers (`LinkServer`, `SwitchServer`, `NetworkServer`), and the
replay seam every external simulator fills.

Narrative guide: [Backends](../guide/backends.md),
[Concurrent & multipartite tenancy](../guide/tenancy.md), and
[Extending the suite](../adopting.md#add-a-backend).

## The replay seam

A supply backend implements exactly one method, `_make_supply(node, peer)`,
returning the delivered-pair stream for an edge.

::: qnetbench.backends.replay

## The reference backend

::: qnetbench.backends.reference.backend
    options:
      heading_level: 3
      members: [ReferenceBackend]

## Multi-tenant servers

::: qnetbench.backends.reference.link
    options:
      heading_level: 3
      members: [LinkServer, LinkRequest]

::: qnetbench.backends.reference.switch
    options:
      heading_level: 3
      members: [SwitchServer]

::: qnetbench.backends.reference.network
    options:
      heading_level: 3
      members: [NetworkServer, TenantPlacement]

## Stabilizer (Stim)

::: qnetbench.backends.stabilizer.backend
    options:
      heading_level: 3
      members: [StabilizerBackend]

::: qnetbench.backends.stabilizer.register
    options:
      heading_level: 3
      members: [StabilizerRegister]

## Trace-file replay

::: qnetbench.backends.tracefile
    options:
      heading_level: 3
      members: [TraceFileBackend, load_supply]

## SeQUeNCe

::: qnetbench.backends.sequence.backend
    options:
      heading_level: 3
      members: [SequenceBackend]

## NetSquid

::: qnetbench.backends.netsquid.backend
    options:
      heading_level: 3
      members: [NetSquidBackend]
