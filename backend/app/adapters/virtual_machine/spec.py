"""Stable VM/host domain requirements shared by every compute adapter."""

VIRTUAL_MACHINE_DOMAIN_SPEC = {
    "id": "virtual_machine",
    "name": "Virtual Machine / Host",
    "short_name": "VM",
    "description": "System, process, service, disk, network and baseline risks of cloud hosts, virtual machines and bare metal.",
    "target_label": "Host / Virtual Machine",
    "adapter_directory": "backend/app/adapters/virtual_machine",
    "skill_namespace": "virtual_machine.*",
    "required_evidence": [
        "agent_status", "system_metrics", "service_status", "disk_and_inode",
        "network", "system_logs", "security_baseline", "recent_changes",
    ],
    "verification_contract": [
        "agent_online", "service_healthy", "resource_pressure_recovered",
        "business_probe_ok", "error_rate_recovered",
    ],
}
