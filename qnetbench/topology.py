"""Network topologies and the physical link model the backends draw from.

Ships single-link (`line2`), hub-and-spoke (`star`), and multi-hop graph builders
(`chain`, `ring`, `grid`, `dumbbell`, and general heterogeneous `graph`), plus
deterministic path-finding helpers used by multi-hop routers and `NetworkServer`.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from qnetbench.api.types import NodeId

LinkNoise = Literal["depolarizing", "dephasing", "bit_flip"]
Edge = frozenset[NodeId]


@dataclass(frozen=True)
class LinkModel:
    """Elementary-link entanglement generation parameters."""

    attempt_latency: float = 1e-3  # mean seconds to deliver one pair
    link_fidelity: float = 0.95  # mean delivered fidelity to Φ+
    fidelity_std: float = 0.01
    # The shape of a delivered pair's error at that fidelity, as a Bell-diagonal state:
    # "depolarizing" spreads it over the three other Bell states (a Werner pair),
    # "dephasing" puts it all on Φ-, and "bit_flip" all on Ψ+.
    noise: LinkNoise = "depolarizing"

    def __post_init__(self) -> None:
        if not math.isfinite(self.attempt_latency) or self.attempt_latency < 0.0:
            raise ValueError(
                f"attempt_latency must be finite and >= 0, got {self.attempt_latency!r}"
            )
        if not math.isfinite(self.link_fidelity) or not (0.0 <= self.link_fidelity <= 1.0):
            raise ValueError(
                f"link_fidelity must be finite in [0, 1], got {self.link_fidelity!r}"
            )
        if not math.isfinite(self.fidelity_std) or self.fidelity_std < 0.0:
            raise ValueError(f"fidelity_std must be finite and >= 0, got {self.fidelity_std!r}")
        if self.noise not in ("depolarizing", "dephasing", "bit_flip"):
            raise ValueError(
                f"noise must be 'depolarizing', 'dephasing', or 'bit_flip', got {self.noise!r}"
            )


@dataclass(frozen=True)
class Topology:
    name: str
    nodes: tuple[NodeId, ...]
    links: dict[frozenset[str], LinkModel]

    def link(self, a: NodeId, b: NodeId) -> LinkModel:
        try:
            return self.links[frozenset((a, b))]
        except KeyError:
            raise KeyError(f"no link between {a!r} and {b!r} in topology {self.name!r}") from None

    def has_link(self, a: NodeId, b: NodeId) -> bool:
        return frozenset((a, b)) in self.links

    def neighbors(self, node: NodeId) -> tuple[NodeId, ...]:
        """Return sorted direct neighbours of `node`."""
        if node not in self.nodes:
            raise KeyError(f"node {node!r} is not in topology {self.name!r}")
        out: list[NodeId] = []
        for edge in self.links:
            if node in edge:
                other = next(iter(edge - {node}))
                out.append(other)
        return tuple(sorted(out))

    def edges(self) -> tuple[tuple[NodeId, NodeId], ...]:
        """Return all undirected edges as canonical sorted `(u, v)` tuples."""
        pairs: list[tuple[NodeId, NodeId]] = []
        for edge in self.links:
            u, v = sorted(edge)
            pairs.append((u, v))
        return tuple(sorted(pairs))

    def shortest_path(
        self,
        src: NodeId,
        dst: NodeId,
        *,
        excluded_edges: Collection[Edge] = (),
    ) -> list[NodeId]:
        """Deterministic fewest-hop path from `src` to `dst` (tie-broken lexicographically)."""
        if src not in self.nodes:
            raise KeyError(f"node {src!r} is not in topology {self.name!r}")
        if dst not in self.nodes:
            raise KeyError(f"node {dst!r} is not in topology {self.name!r}")
        if src == dst:
            return [src]
        blocked = set(excluded_edges)
        visited: set[NodeId] = {src}
        queue: deque[list[NodeId]] = deque([[src]])
        while queue:
            path = queue.popleft()
            curr = path[-1]
            for nxt in self.neighbors(curr):
                if nxt in visited or frozenset((curr, nxt)) in blocked:
                    continue
                new_path = [*path, nxt]
                if nxt == dst:
                    return new_path
                visited.add(nxt)
                queue.append(new_path)
        raise ValueError(f"no path from {src!r} to {dst!r} in topology {self.name!r}")

    def all_simple_paths(
        self,
        src: NodeId,
        dst: NodeId,
        *,
        max_hops: int | None = None,
        excluded_edges: Collection[Edge] = (),
        max_paths: int | None = None,
    ) -> list[list[NodeId]]:
        """Return simple paths from `src` to `dst`, ordered by hop count then node name.

        Uses iterative deepening by hop count so `max_paths` stops early with the
        shortest (and lexicographically first) paths even on large grids.
        """
        if src not in self.nodes:
            raise KeyError(f"node {src!r} is not in topology {self.name!r}")
        if dst not in self.nodes:
            raise KeyError(f"node {dst!r} is not in topology {self.name!r}")
        if max_paths is not None and max_paths < 1:
            raise ValueError(f"max_paths must be at least 1, got {max_paths}")
        if src == dst:
            return [[src]]
        blocked = set(excluded_edges)
        try:
            min_hops = len(self.shortest_path(src, dst, excluded_edges=blocked)) - 1
        except ValueError:
            return []
        limit = (len(self.nodes) - 1) if max_hops is None else min(max_hops, len(self.nodes) - 1)
        if limit < min_hops:
            return []

        paths: list[list[NodeId]] = []

        def dfs(curr: NodeId, path: list[NodeId], seen: set[NodeId], remaining: int) -> bool:
            if remaining == 1:
                if self.has_link(curr, dst) and frozenset((curr, dst)) not in blocked:
                    paths.append([*path, dst])
                    if max_paths is not None and len(paths) >= max_paths:
                        return True
                return False
            for nxt in self.neighbors(curr):
                if nxt == dst or nxt in seen or frozenset((curr, nxt)) in blocked:
                    continue
                seen.add(nxt)
                if dfs(nxt, [*path, nxt], seen, remaining - 1):
                    return True
                seen.remove(nxt)
            return False

        for target_hops in range(min_hops, limit + 1):
            if dfs(src, [src], {src}, target_hops):
                break
        return paths


def _edge_map(
    pairs: Sequence[tuple[NodeId, NodeId]],
    link: LinkModel | None,
    edge_links: Mapping[tuple[NodeId, NodeId], LinkModel] | None = None,
) -> dict[frozenset[str], LinkModel]:
    default = link or LinkModel()
    overrides: dict[frozenset[str], LinkModel] = {}
    if edge_links:
        for (u, v), model in edge_links.items():
            overrides[frozenset((u, v))] = model
    links: dict[frozenset[str], LinkModel] = {}
    for u, v in pairs:
        if u == v:
            raise ValueError(f"self-loop on node {u!r} is not supported")
        key = frozenset((u, v))
        links[key] = overrides.get(key, default)
    return links


def line2(
    a: NodeId = "alice",
    b: NodeId = "bob",
    *,
    link: LinkModel | None = None,
) -> Topology:
    """A single direct link between two nodes."""
    return Topology(name="line2", nodes=(a, b), links={frozenset((a, b)): link or LinkModel()})


def default_topology(roles: list[str], link: LinkModel | None = None) -> Topology:
    """The default topology for an application: a direct link for two roles, or a
    hub-and-spoke star (role[0] = hub) for multipartite applications."""
    if len(roles) == 2:
        return line2(roles[0], roles[1], link=link)
    return star(roles[0], list(roles[1:]), link=link)


def star(
    center: NodeId,
    leaves: list[NodeId],
    *,
    link: LinkModel | None = None,
    edge_links: Mapping[tuple[NodeId, NodeId], LinkModel] | None = None,
) -> Topology:
    """A hub-and-spoke topology: `center` shares a direct link with each leaf.

    Multipartite applications (e.g. anonymous transmission) fuse the hub's
    bipartite pairs into a shared multipartite state.
    """
    pairs = [(center, leaf) for leaf in leaves]
    return Topology(
        name=f"star{1 + len(leaves)}",
        nodes=(center, *leaves),
        links=_edge_map(pairs, link, edge_links),
    )


def chain(
    n: int,
    *,
    link: LinkModel | None = None,
    edge_links: Mapping[tuple[NodeId, NodeId], LinkModel] | None = None,
) -> Topology:
    """An `n`-node repeater line `n0 — n1 — … — n{n-1}`."""
    if n < 2:
        raise ValueError(f"chain requires at least 2 nodes, got {n}")
    nodes = tuple(f"n{i}" for i in range(n))
    pairs = [(nodes[i], nodes[i + 1]) for i in range(n - 1)]
    return Topology(name=f"chain{n}", nodes=nodes, links=_edge_map(pairs, link, edge_links))


def ring(
    n: int,
    *,
    link: LinkModel | None = None,
    edge_links: Mapping[tuple[NodeId, NodeId], LinkModel] | None = None,
) -> Topology:
    """An `n`-node cycle `n0 — n1 — … — n{n-1} — n0`."""
    if n < 3:
        raise ValueError(f"ring requires at least 3 nodes, got {n}")
    nodes = tuple(f"n{i}" for i in range(n))
    pairs = [(nodes[i], nodes[(i + 1) % n]) for i in range(n)]
    return Topology(name=f"ring{n}", nodes=nodes, links=_edge_map(pairs, link, edge_links))


def grid(
    rows: int,
    cols: int,
    *,
    link: LinkModel | None = None,
    edge_links: Mapping[tuple[NodeId, NodeId], LinkModel] | None = None,
) -> Topology:
    """A 2D `rows × cols` mesh with nodes named `r{r}c{c}`."""
    if rows < 1 or cols < 1 or rows * cols < 2:
        raise ValueError(f"grid requires at least 2 nodes, got {rows}x{cols}")
    nodes = tuple(f"r{r}c{c}" for r in range(rows) for c in range(cols))
    pairs: list[tuple[NodeId, NodeId]] = []
    for r in range(rows):
        for c in range(cols):
            if r + 1 < rows:
                pairs.append((f"r{r}c{c}", f"r{r + 1}c{c}"))
            if c + 1 < cols:
                pairs.append((f"r{r}c{c}", f"r{r}c{c + 1}"))
    return Topology(
        name=f"grid{rows}x{cols}", nodes=nodes, links=_edge_map(pairs, link, edge_links)
    )


def dumbbell(
    left: int = 2,
    right: int = 2,
    *,
    link: LinkModel | None = None,
    bridge_link: LinkModel | None = None,
    edge_links: Mapping[tuple[NodeId, NodeId], LinkModel] | None = None,
) -> Topology:
    """Two star clusters (`L0..`, `R0..`) joined by a shared bottleneck bridge `h0 — h1`."""
    if left < 1 or right < 1:
        raise ValueError(f"dumbbell requires >= 1 leaf per side, got left={left}, right={right}")
    left_nodes = [f"L{i}" for i in range(left)]
    right_nodes = [f"R{i}" for i in range(right)]
    nodes = tuple([*left_nodes, "h0", "h1", *right_nodes])
    pairs = [(u, "h0") for u in left_nodes] + [("h0", "h1")] + [("h1", v) for v in right_nodes]
    merged: dict[tuple[NodeId, NodeId], LinkModel] = {}
    if bridge_link is not None:
        merged[("h0", "h1")] = bridge_link
    if edge_links:
        merged.update(edge_links)
    return Topology(
        name=f"dumbbell{left}x{right}",
        nodes=nodes,
        links=_edge_map(pairs, link, merged or None),
    )


def graph(
    name: str,
    edges: Sequence[tuple[NodeId, NodeId] | tuple[NodeId, NodeId, LinkModel]],
    *,
    link: LinkModel | None = None,
) -> Topology:
    """Build an arbitrary undirected topology with optional per-edge `LinkModel`s."""
    if not edges:
        raise ValueError("graph requires at least one edge")
    default = link or LinkModel()
    seen_nodes: list[NodeId] = []
    node_set: set[NodeId] = set()
    links: dict[frozenset[str], LinkModel] = {}
    for entry in edges:
        if len(entry) == 2:
            u, v = entry
            model = default
        else:
            u, v, model = entry
        if u == v:
            raise ValueError(f"self-loop on node {u!r} is not supported")
        for node in (u, v):
            if node not in node_set:
                node_set.add(node)
                seen_nodes.append(node)
        links[frozenset((u, v))] = model
    return Topology(name=name, nodes=tuple(seen_nodes), links=links)
