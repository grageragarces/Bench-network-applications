"""qnetbench.policies — the arbitration seam and its baseline policies."""

from qnetbench.policies.base import MatchingPolicy, Path, PendingRequest, Policy, RoutingPolicy
from qnetbench.policies.builtin import (
    _REGISTRY,
    Edf,
    FidelityFirst,
    Fifo,
    available_policies,
    get_policy,
    register_policy,
)
from qnetbench.policies.routing import (
    FidelityAwareRouting,
    MaxEdgeDisjointRouting,
    ShortestPathRouting,
    expected_path_fidelity,
    expected_path_latency,
    path_edges,
)

for _routing_policy in (
    ShortestPathRouting(),
    FidelityAwareRouting(),
    MaxEdgeDisjointRouting(),
):
    if _routing_policy.name not in _REGISTRY:
        register_policy(_routing_policy)

__all__ = [
    "Edf",
    "FidelityAwareRouting",
    "FidelityFirst",
    "Fifo",
    "MatchingPolicy",
    "MaxEdgeDisjointRouting",
    "Path",
    "PendingRequest",
    "Policy",
    "RoutingPolicy",
    "ShortestPathRouting",
    "available_policies",
    "expected_path_fidelity",
    "expected_path_latency",
    "get_policy",
    "path_edges",
    "register_policy",
]
