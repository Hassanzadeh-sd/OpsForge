"""Stable database domain requirements shared by every database adapter."""

DATABASE_DOMAIN_SPEC = {
    "id": "database",
    "name": "Database",
    "short_name": "DB",
    "description": "instances, clusters, replication, connections, SQL, locks, capacity, backup and recovery risks.",
    "target_label": "Database Instance / Cluster",
    "adapter_directory": "backend/app/adapters/database",
    "skill_namespace": "database.*",
    "required_evidence": [
        "connectivity", "instance_role", "active_sessions", "slow_queries",
        "lock_waits", "replication", "capacity", "backup_status", "recent_changes",
    ],
    "verification_contract": [
        "connectivity_recovered", "replication_healthy", "lock_wait_recovered",
        "business_probe_ok", "error_rate_recovered",
    ],
}
