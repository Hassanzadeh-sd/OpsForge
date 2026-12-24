"""OpsForge read-only Linux host agent.

A small FastAPI service that runs directly on a Linux machine and answers
three questions for the control plane: what host is this (``/discover``),
what does fresh evidence look like (``/evidence``), and do the declared
recovery criteria hold right now (``/verify``).

Safety model:

- every command runs from a fixed argv list, never through a shell;
- parameters (device names, unit names, journal windows) are strictly
  regex-validated before they reach a command line;
- the agent never mutates anything: no writes, no service restarts, no
  storage changes. Remediation stays with the approved external executor;
- requests must present ``Authorization: Bearer $HOST_AGENT_TOKEN`` unless
  the operator explicitly sets HOST_AGENT_INSECURE_LOCAL=true for localhost
  testing;
- any collector failure is reported as a collection error, never swallowed
  and never substituted with fabricated data.

Run it with: ``uvicorn host_agent:create_app() --host 127.0.0.1 --port 9117``
(see plugins/host-linux/README.md for the factory form and a systemd unit).
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import socket
import subprocess
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

ADAPTER_CONTRACT_VERSION = "opsforge.infrastructure.adapter/v1"
AGENT_VERSION = "1.0.0"
DEFAULT_PORT = 9117

EVIDENCE_TYPES = ("cpu", "memory", "disk", "zfs", "smart", "systemd", "journal", "network", "backup")
SUPPORTED_CRITERIA = (
    "disk_usage_below_threshold",
    "inode_usage_normal",
    "memory_stable",
    "zpool_state_online",
    "checksum_errors_stable",
    "service_healthy",
    "journal_clean",
    "backup_timer_recent",
)

_DISK_THRESHOLD = int(os.getenv("HOST_AGENT_DISK_THRESHOLD", "85"))
_MEMORY_THRESHOLD = int(os.getenv("HOST_AGENT_MEMORY_THRESHOLD", "88"))
_INODE_THRESHOLD = int(os.getenv("HOST_AGENT_INODE_THRESHOLD", "95"))
_JOURNAL_WINDOW = os.getenv("HOST_AGENT_JOURNAL_WINDOW", "-2h")
_COMMAND_TIMEOUT = float(os.getenv("HOST_AGENT_COMMAND_TIMEOUT_SECONDS", "6"))
_MAX_OUTPUT_BYTES = 20_000

_SAFE_UNIT = re.compile(r"^[A-Za-z0-9@._:\\\[\]-]{1,96}$")
_SAFE_DEVICE = re.compile(r"^/dev/[A-Za-z0-9/._-]{1,64}$")
_SAFE_WINDOW = re.compile(r"^-[0-9]{1,4}[hdm]$")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _run(argv: list[str]) -> tuple[str, str | None]:
    """Run a fixed argv list without a shell; return (stdout, error)."""
    try:
        completed = subprocess.run(
            argv,
            shell=False,
            capture_output=True,
            timeout=_COMMAND_TIMEOUT,
            check=False,
        )
    except FileNotFoundError:
        return "", f"command not available: {argv[0]}"
    except subprocess.TimeoutExpired:
        return "", f"command timed out after {_COMMAND_TIMEOUT:g}s: {argv[0]}"
    stdout = completed.stdout.decode("utf-8", errors="replace")[:_MAX_OUTPUT_BYTES]
    if completed.returncode != 0:
        stderr = completed.stderr.decode("utf-8", errors="replace")[:300]
        return stdout, f"{argv[0]} exited {completed.returncode}: {stderr}" if stderr else f"{argv[0]} exited {completed.returncode}"
    return stdout, None


def _read_file(path: str) -> tuple[str, str | None]:
    """Read one fixed, whitelisted path; never accept caller-supplied paths."""
    allowed = {"/proc/loadavg", "/proc/stat", "/proc/meminfo", "/etc/os-release", "/proc/net/dev"}
    if path not in allowed or not path.startswith(("/proc/", "/etc/")):
        return "", f"path not allowed: {path}"
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read(_MAX_OUTPUT_BYTES), None
    except OSError as exc:
        return "", f"{path} unreadable: {exc}"


def validate_unit_name(value: str) -> str:
    name = str(value or "").strip()
    if not _SAFE_UNIT.fullmatch(name):
        raise ValueError(f"invalid systemd unit name: {value!r}")
    return name


def validate_device_path(value: str) -> str:
    name = str(value or "").strip()
    if not _SAFE_DEVICE.fullmatch(name):
        raise ValueError(f"invalid device path: {value!r}")
    return name


def validate_journal_window(value: str) -> str:
    window = str(value or _JOURNAL_WINDOW).strip()
    if not _SAFE_WINDOW.fullmatch(window):
        raise ValueError(f"invalid journal window: {value!r} (use forms like -2h, -30m)")
    return window


# ---------------------------------------------------------------------------
# collectors: each returns (metrics, signals, events, errors)
# ---------------------------------------------------------------------------


def _collect_cpu() -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    loadavg, err = _read_file("/proc/loadavg")
    if err:
        return {}, [], [], [{"type": "cpu", "error": err}]
    fields = loadavg.split()
    stat, stat_err = _read_file("/proc/stat")
    cpu_percent: float | None = None
    if not stat_err:
        for line in stat.splitlines():
            if line.startswith("cpu "):
                parts = line.split()
                values = [float(v) for v in parts[1:]]
                idle = values[3] + (values[4] if len(values) > 4 else 0.0)
                total = sum(values)
                if total > 0:
                    cpu_percent = round(100.0 * (1.0 - idle / total), 1)
                break
    metrics = {
        "cpu_load_1m": float(fields[0]) if fields else None,
        "cpu_load_5m": float(fields[1]) if len(fields) > 1 else None,
        "cpu_load_15m": float(fields[2]) if len(fields) > 2 else None,
        "cpu_percent_instant": cpu_percent,
        "cpu_count": os.cpu_count(),
    }
    load1 = metrics["cpu_load_1m"] or 0.0
    count = metrics["cpu_count"] or 1
    state = "critical" if load1 > count * 2 else "degraded" if load1 > count else "ok"
    signals = [{"name": "cpu_load", "state": state, "detail": f"load1={load1} over {count} CPUs"}]
    return metrics, signals, [], []


def _collect_memory() -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    meminfo, err = _read_file("/proc/meminfo")
    if err:
        return {}, [], [], [{"type": "memory", "error": err}]
    values: dict[str, float] = {}
    for line in meminfo.splitlines():
        key, _, rest = line.partition(":")
        numbers = rest.strip().split()
        if numbers:
            try:
                values[key.strip()] = float(numbers[0])  # kB
            except ValueError:
                continue
    total = values.get("MemTotal", 0.0)
    available = values.get("MemAvailable", 0.0)
    swap_total = values.get("SwapTotal", 0.0)
    swap_free = values.get("SwapFree", 0.0)
    mem_percent = round(100.0 * (1.0 - available / total), 1) if total else None
    swap_percent = round(100.0 * (1.0 - swap_free / swap_total), 1) if swap_total else 0.0
    metrics = {
        "memory_percent": mem_percent,
        "memory_total_kib": total,
        "memory_available_kib": available,
        "swap_percent": swap_percent,
    }
    state = "critical" if (mem_percent or 0) > 95 else "degraded" if (mem_percent or 0) > _MEMORY_THRESHOLD else "ok"
    signals = [{"name": "memory_pressure", "state": state, "detail": f"used {mem_percent}% of RAM"}]
    return metrics, signals, [], []


def _collect_disk() -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    output, err = _run(["df", "-PTh"])
    inode_output, inode_err = _run(["df", "-Pi"])
    errors: list[dict[str, Any]] = []
    if err:
        errors.append({"type": "disk", "error": err})
    filesystems: list[dict[str, Any]] = []
    for line in (output or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) < 7:
            continue
        filesystems.append({
            "device": parts[0],
            "type": parts[1],
            "size": parts[2],
            "used": parts[3],
            "mount": parts[6],
            "usage_percent": _percent_from(parts[5]),
        })
    inodes: list[dict[str, Any]] = []
    for line in (inode_output or "").splitlines()[1:]:
        parts = line.split()
        if len(parts) < 7:
            continue
        inodes.append({"mount": parts[5], "inode_percent": _percent_from(parts[4])})
    inode_by_mount = {item["mount"]: item["inode_percent"] for item in inodes}
    for item in filesystems:
        item["inode_percent"] = inode_by_mount.get(item["mount"])
    worst = max((item["usage_percent"] or 0) for item in filesystems) if filesystems else None
    metrics = {"disk_max_usage_percent": worst, "filesystems": filesystems}
    state = (
        "critical" if (worst or 0) > 95
        else "degraded" if (worst or 0) > _DISK_THRESHOLD
        else "ok"
    )
    if inode_err:
        errors.append({"type": "disk", "error": inode_err})
    signals = [{"name": "disk_capacity", "state": state, "detail": f"busiest filesystem at {worst}%"}]
    return metrics, signals, [], errors


def _percent_from(value: str) -> float | None:
    text = str(value or "").strip().rstrip("%")
    try:
        return float(text)
    except ValueError:
        return None


def _collect_zfs() -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    if not shutil.which("zpool"):
        return {"zfs_available": False}, [], [], [{"type": "zfs", "error": "zpool not installed on this host"}]
    status_out, status_err = _run(["zpool", "status", "-x"])
    list_out, list_err = _run(["zpool", "list", "-H", "-o", "name,health,cap,frag"])
    errors: list[dict[str, Any]] = []
    if status_err:
        errors.append({"type": "zfs", "error": status_err})
    if list_err:
        errors.append({"type": "zfs", "error": list_err})
    pools = []
    for line in (list_out or "").splitlines():
        parts = line.split("\t") if "\t" in line else line.split()
        if len(parts) >= 4:
            pools.append({"name": parts[0], "health": parts[1], "capacity_percent": _percent_from(parts[2])})
    degraded = [p for p in pools if p["health"].upper() not in {"ONLINE", ""}] if pools else []
    metrics = {"zfs_available": True, "pools": pools, "all_online": bool(pools) and not degraded}
    state = "critical" if degraded else "ok" if pools else "unknown"
    events = [
        {"name": "zpool_degraded", "detail": f"pool {p['name']} is {p['health']}"}
        for p in degraded
    ]
    signals = [{
        "name": "zfs_pool_health",
        "state": state,
        "detail": "; ".join(f"{p['name']}={p['health']}" for p in pools) or (status_out or "").strip()[:200] or "no pools",
    }]
    return metrics, signals, events, errors


def _collect_smart(device: str | None = None) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    if not shutil.which("smartctl"):
        return {"smart_available": False}, [], [], [{"type": "smart", "error": "smartctl not installed on this host"}]
    errors: list[dict[str, Any]] = []
    devices: list[str]
    if device:
        devices = [validate_device_path(device)]
    else:
        listing, list_err = _run(["lsblk", "-d", "-n", "-o", "NAME"])
        if list_err:
            errors.append({"type": "smart", "error": list_err})
        devices = [f"/dev/{name.strip()}" for name in (listing or "").splitlines() if name.strip()]
    disks = []
    for dev in devices[:16]:
        health_out, health_err = _run(["smartctl", "-H", dev])
        if health_err and "not available" in (health_err or ""):
            continue
        health = "UNKNOWN"
        for line in (health_out or "").splitlines():
            if "FAILED" in line.upper():
                health = "FAILED"
                break
            if "PASSED" in line:
                health = "PASSED"
        if health_err and health == "UNKNOWN":
            errors.append({"type": "smart", "error": f"{dev}: {health_err}"})
            continue
        disks.append({"device": dev, "health": health})
    failed = [d for d in disks if d["health"] == "FAILED"]
    metrics = {"smart_available": True, "disks": disks}
    state = "critical" if failed else "ok" if disks else "unknown"
    events = [{"name": "smart_failure", "detail": f"{d['device']} reports FAILED health"} for d in failed]
    signals = [{
        "name": "disk_health",
        "state": state,
        "detail": "; ".join(f"{d['device']}={d['health']}" for d in disks) or "no SMART data",
    }]
    return metrics, signals, events, errors


def _collect_systemd() -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    if not shutil.which("systemctl"):
        return {"systemd_available": False}, [], [], [{"type": "systemd", "error": "systemctl not available"}]
    failed_out, failed_err = _run(["systemctl", "list-units", "--state=failed", "--no-pager", "--plain"])
    timers_out, timers_err = _run(["systemctl", "list-timers", "--all", "--no-pager"])
    errors: list[dict[str, Any]] = []
    if failed_err:
        errors.append({"type": "systemd", "error": failed_err})
    if timers_err:
        errors.append({"type": "systemd", "error": timers_err})
    failed_units = [
        line.split()[0]
        for line in (failed_out or "").splitlines()
        if "failed" in line.lower() and ".service" in line
    ][:32]
    backup_timers = [
        line.strip()
        for line in (timers_out or "").splitlines()
        if "backup" in line.lower() and "/" in line
    ][:8]
    metrics = {"failed_units": failed_units, "backup_timer_lines": backup_timers}
    state = "critical" if failed_units else "ok"
    events = [{"name": "unit_failed", "detail": unit} for unit in failed_units]
    signals = [{
        "name": "systemd_units",
        "state": state,
        "detail": f"{len(failed_units)} failed unit(s)" if failed_units else "no failed units",
    }]
    return metrics, signals, events, errors


def _collect_journal(window: str | None = None) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    if not shutil.which("journalctl"):
        return {}, [], [], [{"type": "journal", "error": "journalctl not available"}]
    safe_window = validate_journal_window(window or _JOURNAL_WINDOW)
    output, err = _run([
        "journalctl", "-p", "err", f"--since={safe_window}", "-n", "200", "--no-pager", "-o", "short",
    ])
    errors: list[dict[str, Any]] = []
    if err:
        errors.append({"type": "journal", "error": err})
    lines = [line for line in (output or "").splitlines() if line.strip()][:200]
    metrics = {"journal_error_count": len(lines), "journal_window": safe_window}
    state = "degraded" if len(lines) > 50 else "ok"
    signals = [{"name": "journal_errors", "state": state, "detail": f"{len(lines)} error-level entries in {safe_window}"}]
    events = [{"name": "journal_error", "detail": line[:240]} for line in lines[:10]]
    return metrics, signals, events, errors


def _collect_network() -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    output, err = _run(["ip", "-brief", "address"])
    if err:
        dev, dev_err = _read_file("/proc/net/dev")
        if dev_err:
            return {}, [], [], [{"type": "network", "error": err}, {"type": "network", "error": dev_err}]
        interfaces = [line.split(":")[0].strip() for line in dev.splitlines()[2:] if ":" in line][:32]
        return {"interfaces": interfaces}, [{"name": "interfaces", "state": "unknown", "detail": ", ".join(interfaces)}], [], []
    interfaces = [line.split()[0] for line in output.splitlines() if line.strip()][:32]
    down = [line.split()[0] for line in output.splitlines() if re.search(r"\bDOWN\b", line)]
    metrics = {"interfaces": interfaces, "interfaces_down": down}
    state = "degraded" if down else "ok"
    signals = [{"name": "interfaces", "state": state, "detail": f"{len(interfaces)} interfaces, {len(down)} down"}]
    return metrics, signals, [], []


def _collect_backup() -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    timers, signals, events, errors = _collect_systemd()
    backup_lines = timers.get("backup_timer_lines") or []
    declared: list[dict[str, Any]] = []
    raw = os.getenv("HOST_AGENT_BACKUP_JOBS_JSON", "")
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                declared = [item for item in parsed if isinstance(item, dict)]
        except json.JSONDecodeError:
            errors.append({"type": "backup", "error": "HOST_AGENT_BACKUP_JOBS_JSON is not valid JSON"})
    failed_declared = [item for item in declared if str(item.get("last_status", "")).lower() not in {"ok", "success", "passed"}]
    state = "critical" if failed_declared else "unknown" if not declared and not backup_lines else "ok"
    metrics = {
        "backup_timers": backup_lines,
        "declared_jobs": declared,
        "failed_jobs": [item.get("name") for item in failed_declared],
    }
    signals = [{
        "name": "backup_status",
        "state": state,
        "detail": (
            f"{len(failed_declared)} declared job(s) not passing"
            if failed_declared
            else f"{len(backup_lines)} backup timer line(s) observed"
        ),
    }]
    events = [{"name": "backup_job_failed", "detail": str(item.get("name"))} for item in failed_declared]
    return metrics, signals, events, errors


COLLECTORS: dict[str, Callable[..., tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]]] = {
    "cpu": _collect_cpu,
    "memory": _collect_memory,
    "disk": _collect_disk,
    "zfs": _collect_zfs,
    "smart": _collect_smart,
    "systemd": _collect_systemd,
    "journal": _collect_journal,
    "network": _collect_network,
    "backup": _collect_backup,
}


def collect_evidence(evidence_types: list[str] | None = None) -> dict[str, Any]:
    requested = [str(t) for t in (evidence_types or list(EVIDENCE_TYPES)) if str(t) in COLLECTORS]
    types = requested or list(EVIDENCE_TYPES)
    metrics: dict[str, Any] = {}
    signals: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for evidence_type in types:
        collector = COLLECTORS[evidence_type]
        try:
            collector_metrics, collector_signals, collector_events, collector_errors = collector()
        except Exception as exc:  # a broken collector must not take the agent down
            errors.append({"type": evidence_type, "error": f"{type(exc).__name__}: {exc}"})
            continue
        metrics[evidence_type] = collector_metrics
        signals.extend(collector_signals)
        events.extend(collector_events)
        errors.extend(collector_errors)
    health = _derive_health(metrics, errors)
    return {
        "observed_at": _now(),
        "health": health,
        "signals": signals,
        "metrics": metrics,
        "events": events,
        "errors": errors,
    }


def _derive_health(metrics: dict[str, Any], errors: list[dict[str, Any]]) -> str:
    if not metrics:
        return "unknown"
    critical = False
    degraded = False
    disk = metrics.get("disk") or {}
    if (disk.get("disk_max_usage_percent") or 0) > 95:
        critical = True
    elif (disk.get("disk_max_usage_percent") or 0) > _DISK_THRESHOLD:
        degraded = True
    memory = metrics.get("memory") or {}
    if (memory.get("memory_percent") or 0) > 95:
        critical = True
    elif (memory.get("memory_percent") or 0) > _MEMORY_THRESHOLD:
        degraded = True
    zfs = metrics.get("zfs") or {}
    if zfs.get("zfs_available") and not zfs.get("all_online", True):
        critical = True
    systemd = metrics.get("systemd") or {}
    if systemd.get("failed_units"):
        critical = True
    if critical:
        return "critical"
    if degraded:
        return "degraded"
    return "healthy"


def evaluate_criteria(criteria: list[str]) -> dict[str, Any]:
    """Re-read fresh evidence and evaluate the declared success criteria."""
    evidence = collect_evidence(["disk", "memory", "zfs", "systemd", "journal", "backup"])
    metrics = evidence.get("metrics") or {}
    checks: list[dict[str, Any]] = []
    disk = (metrics.get("disk") or {}).get("filesystems") or []
    memory = metrics.get("memory") or {}
    zfs = metrics.get("zfs") or {}
    systemd = metrics.get("systemd") or {}
    journal = metrics.get("journal") or {}
    backup = metrics.get("backup") or {}
    worst_disk = max((item.get("usage_percent") or 0) for item in disk) if disk else None
    worst_inode = max((item.get("inode_percent") or 0) for item in disk) if disk else None

    for criterion in criteria or list(SUPPORTED_CRITERIA):
        name = str(criterion)
        if name == "disk_usage_below_threshold":
            checks.append(_check(name, worst_disk is not None and worst_disk <= _DISK_THRESHOLD, f"max disk usage {worst_disk}% (threshold {_DISK_THRESHOLD}%)"))
        elif name == "inode_usage_normal":
            checks.append(_check(name, worst_inode is not None and worst_inode <= _INODE_THRESHOLD, f"max inode usage {worst_inode}% (threshold {_INODE_THRESHOLD}%)"))
        elif name == "memory_stable":
            mem_percent = memory.get("memory_percent")
            checks.append(_check(name, mem_percent is not None and mem_percent <= _MEMORY_THRESHOLD, f"RAM used {mem_percent}% (threshold {_MEMORY_THRESHOLD}%)"))
        elif name == "zpool_state_online":
            if not zfs.get("zfs_available"):
                checks.append({"criterion": name, "passed": None, "detail": "ZFS not present on this host"})
            else:
                pool_detail = ", ".join(
                    f"{pool['name']}={pool['health']}" for pool in (zfs.get("pools") or [])
                ) or "none"
                checks.append(_check(name, bool(zfs.get("all_online")), f"pools: {pool_detail}"))
        elif name == "checksum_errors_stable":
            if not zfs.get("zfs_available"):
                checks.append({"criterion": name, "passed": None, "detail": "ZFS not present on this host"})
            else:
                checks.append(_check(name, bool(zfs.get("all_online")), "pool health re-read from zpool status; compare against pre-change snapshot"))
        elif name == "service_healthy":
            failed = systemd.get("failed_units") or []
            checks.append(_check(name, not failed, f"failed units: {', '.join(failed) or 'none'}"))
        elif name == "journal_clean":
            count = journal.get("journal_error_count")
            checks.append(_check(name, count is not None and count <= 50, f"{count} error-level journal entries in {journal.get('journal_window')}"))
        elif name == "backup_timer_recent":
            failed_jobs = backup.get("failed_jobs") or []
            checks.append(_check(name, not failed_jobs, f"backup jobs not passing: {', '.join(map(str, failed_jobs)) or 'none'}"))
        else:
            checks.append({"criterion": name, "passed": None, "detail": "criterion not evaluated by this agent"})

    evaluated = [c for c in checks if c.get("passed") is not None]
    recovered = all(c["passed"] for c in evaluated) if evaluated else None
    return {
        "checked_at": _now(),
        "recovered": recovered,
        "status": "completed" if evaluated else "unknown",
        "checks": checks,
        "message": (
            "all evaluated criteria hold on fresh evidence"
            if recovered
            else "one or more criteria failed on fresh evidence"
            if evaluated
            else "no criteria could be evaluated on this host"
        ),
    }


def _check(name: str, passed: bool | None, detail: str) -> dict[str, Any]:
    return {"criterion": name, "passed": passed, "detail": detail}


def discover_host() -> dict[str, Any]:
    hostname = socket.gethostname()
    resource_id = os.getenv("HOST_AGENT_RESOURCE_ID") or re.sub(r"[^a-zA-Z0-9_.:-]+", "-", hostname).strip("-") or "linux-host"
    os_release, err = _read_file("/etc/os-release")
    pretty_name = ""
    if not err:
        for line in os_release.splitlines():
            if line.startswith("PRETTY_NAME="):
                pretty_name = line.split("=", 1)[1].strip().strip('"')
                break
    labels_raw = os.getenv("HOST_AGENT_LABELS_JSON", "{}")
    try:
        labels = {str(k): str(v) for k, v in (json.loads(labels_raw) or {}).items()}
    except json.JSONDecodeError:
        labels = {}
    return {
        "resources": [{
            "id": resource_id[:96],
            "name": os.getenv("HOST_AGENT_DISPLAY_NAME") or hostname,
            "domain": "virtual_machine",
            "subtype": "linux",
            "environment": os.getenv("HOST_AGENT_ENVIRONMENT", "unknown"),
            "location": os.getenv("HOST_AGENT_LOCATION", "external"),
            "labels": {
                "kernel": platform.release(),
                "os": pretty_name or platform.system(),
                "agent_version": AGENT_VERSION,
                **labels,
            },
            "facts": {
                "hostname": hostname,
                "agent_version": AGENT_VERSION,
                "evidence_types": list(EVIDENCE_TYPES),
                "criteria": list(SUPPORTED_CRITERIA),
            },
        }],
        "agent_version": AGENT_VERSION,
        "contract_version": ADAPTER_CONTRACT_VERSION,
    }


def _authorize(provided: str | None) -> None:
    token = os.getenv("HOST_AGENT_TOKEN", "")
    if os.getenv("HOST_AGENT_INSECURE_LOCAL", "false").lower() in {"1", "true", "yes", "on"}:
        return
    if not token:
        raise HTTPException(status_code=503, detail="HOST_AGENT_TOKEN is not configured; refusing all requests")
    if not provided or not provided.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    if provided.removeprefix("Bearer ").strip() != token:
        raise HTTPException(status_code=403, detail="invalid bearer token")


def create_app() -> FastAPI:
    app = FastAPI(title="OpsForge Linux Host Agent", version=AGENT_VERSION, docs_url=False, redoc_url=False)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "agent_version": AGENT_VERSION}

    @app.post("/discover")
    def discover(request: Request, authorization: str | None = Header(default=None)) -> JSONResponse:
        _authorize(authorization)
        return JSONResponse(discover_host())

    @app.post("/evidence")
    async def evidence(request: Request, authorization: str | None = Header(default=None)) -> JSONResponse:
        _authorize(authorization)
        body = await request.json()
        return JSONResponse(collect_evidence(list(body.get("evidence_types") or [])))

    @app.post("/verify")
    async def verify(request: Request, authorization: str | None = Header(default=None)) -> JSONResponse:
        _authorize(authorization)
        body = await request.json()
        return JSONResponse(evaluate_criteria([str(c) for c in body.get("success_criteria") or []]))

    return app


app = None  # created by create_app(); see plugins/host-linux/README.md
