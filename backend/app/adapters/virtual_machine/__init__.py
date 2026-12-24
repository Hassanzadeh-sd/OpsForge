"""Virtual machine and host adapter extension point.

OpsForge ships a first in-process adapter here: the read-only Linux host
adapter that talks to the agent from ``plugins/host-linux``.
"""

from .linux_host import LinuxHostAdapter, adapters_from_env, register_host_adapters_from_env
from .spec import VIRTUAL_MACHINE_DOMAIN_SPEC

__all__ = [
    "VIRTUAL_MACHINE_DOMAIN_SPEC",
    "LinuxHostAdapter",
    "adapters_from_env",
    "register_host_adapters_from_env",
]
