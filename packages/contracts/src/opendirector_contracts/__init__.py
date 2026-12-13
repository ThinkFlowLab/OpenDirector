"""JSON Schema authority shared by the local host, CLI, and web generator."""

from .catalog import ContractCatalog, ContractError

__all__ = ["ContractCatalog", "ContractError"]
__version__ = "0.1.0"
