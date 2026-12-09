"""Camada de integração com o Microsoft AIOpsLab (SocialNetwork + Korrel8r)."""

from .orchestrator_bridge import OrchestratorBridge
from .problems import CUSTOM_SOCIAL_NET_PROBLEMS, ProblemSpec, list_social_network_problems
from .socialnet_app import LocalSocialNetworkApp, configure_aiopslab_social_network

__all__ = [
    "CUSTOM_SOCIAL_NET_PROBLEMS",
    "LocalSocialNetworkApp",
    "OrchestratorBridge",
    "ProblemSpec",
    "configure_aiopslab_social_network",
    "list_social_network_problems",
]
