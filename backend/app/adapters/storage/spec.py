"""Stable enterprise-storage requirements shared by every storage adapter."""

STORAGE_DOMAIN_SPEC = {
    "id": "storage",
    "name": "Enterprise Storage",
    "short_name": "Storage",
    "description": "NAS, SAN, CSI, Ceph with storage array pool capacity, volume, path, ACL, snapshots and performance risks.",
    "target_label": "Storage System / Storage Pool / Volume",
    "adapter_directory": "backend/app/adapters/storage",
    "skill_namespace": "storage.*",
    "required_evidence": [
        "system_health", "pool_capacity", "volume_status", "path_health",
        "latency_iops", "acl", "snapshot", "replication", "recent_changes",
    ],
    "verification_contract": [
        "paths_healthy", "volume_online", "capacity_safe", "latency_recovered",
        "consumer_mount_ok", "business_probe_ok",
    ],
}
