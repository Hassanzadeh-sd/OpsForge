"""Stable network operation-domain contract."""

NETWORK_DOMAIN_SPEC = {
    "id": "network",
    "name": "Network",
    "short_name": "Network",
    "description": "switching/routing, links, load balancing, DNS, ACL and security policy risk.",
    "target_label": "Network Domain / Devices / Link / Policy",
    "adapter_directory": "backend/app/adapters/network",
    "skill_namespace": "network.*",
    "required_evidence": [
        "topology", "interface_state", "latency", "packet_loss", "routing",
        "dns", "load_balancer", "policy", "recent_changes",
    ],
    "verification_contract": [
        "path_reachable", "link_quality_recovered", "policy_effective",
        "dns_load_balancer_healthy", "business_probe_ok",
    ],
    "implementation": "extension_contract",
}
