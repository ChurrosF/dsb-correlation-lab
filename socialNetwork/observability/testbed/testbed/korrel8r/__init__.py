"""Conector Korrel8r CLI e definições de ferramentas para Function Calling."""

from .cli_wrapper import Korrel8rCLIWrapper
from .tool_definitions import get_agent_tools_schema

__all__ = ["Korrel8rCLIWrapper", "get_agent_tools_schema"]

