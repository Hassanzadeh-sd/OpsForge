"""SLO, error budget, and application release governance interfaces. """

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
import re
from typing import Any, Awaitable, Callable

from fastapi import APIRouter, HTTPException, Request
import httpx
import yaml

from backend.app.domain.slo import evaluate_error_budget
from backend.app.schemas.reliability import ApprovalRequest, ObjectiveRequest, ReleaseRequest
from backend.app.services.reliability_store import ReliabilityStore


GateEvaluator = Callable[..., dict[str, Any]]
ReleaseSubmitter = Callable[[dict[str, Any], str], Awaitable[dict[str, Any]]]


@dataclass
class ReliabilityDependencies:
    store: ReliabilityStore
    gate_evaluator: GateEvaluator
    submit_release: ReleaseSubmitter


ALLOWED_RELEASE_KINDS = {"Deployment", "StatefulSet", "DaemonSet"}
MUTABLE_IMAGE_TAGS = {"", "latest", "main", "master", "dev", "snapshot"}


def _image_is_immutable(image: str) -> bool:
    image = str(image or "").strip()
    if not image:
        return False
    if "@sha256:" in image:
        return True
    tail = image.rsplit("/", 1)[-1]
    tag = tail.rsplit(":", 1)[-1].lower() if ":" in tail else ""
    return tag not in MUTABLE_IMAGE_TAGS


def _validate_release_manifest(raw_yaml: str, request: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        documents = [item for item in yaml.safe_load_all(raw_yaml) if item is not None]
    except yaml.YAMLError as exc:
        raise HTTPException(status_code=422, detail=f"YAML 解析失败: {exc}") from exc
    if len(documents) != 1 or not isinstance(documents[0], dict):
        raise HTTPException(status_code=422, detail="Each release must submit one and only one Kubernetes Workload YAML. ")
    manifest = documents[0]
    kind = str(manifest.get("kind") or "")
    api_version = str(manifest.get("apiVersion") or "")
    metadata = manifest.get("metadata") or {}
    spec = manifest.get("spec") or {}
    if kind not in ALLOWED_RELEASE_KINDS or api_version != "apps/v1":
        raise HTTPException(status_code=422, detail="Release governance currently accepts only apps/v1 Deployment, StatefulSet, and DaemonSet. ")
    name = str(metadata.get("name") or "")
    namespace = str(metadata.get("namespace") or request.get("namespace") or "default")
    if not re.fullmatch(r"[a-z0-9]([-a-z0-9.]*[a-z0-9])?", name or ""):
        raise HTTPException(status_code=422, detail="The YAML metadata.name is not a valid Kubernetes name. ")
    if namespace != request.get("namespace"):
        raise HTTPException(status_code=422, detail="The YAML namespace must match the selected release scope. ")
    if request.get("release_mode") == "existing":
        if kind != request.get("workload_kind") or name != request.get("workload_name"):
            raise HTTPException(status_code=422, detail="The YAML kind/name must exactly match the selected Workload. ")
    pod_spec = (((spec.get("template") or {}).get("spec")) or {})
    forbidden = [key for key in ("hostNetwork", "hostPID", "hostIPC") if pod_spec.get(key)]
    if forbidden:
        raise HTTPException(status_code=422, detail=f"生产发布禁止启用: {', '.join(forbidden)}")
    if pod_spec.get("serviceAccountName") and pod_spec.get("automountServiceAccountToken", True):
        raise HTTPException(status_code=422, detail="When a Workload uses a ServiceAccount, automountServiceAccountToken=false must be set explicitly, or a security exception approval is required. ")
    for volume in pod_spec.get("volumes") or []:
        if isinstance(volume, dict) and volume.get("hostPath"):
            raise HTTPException(status_code=422, detail="hostPath volumes are forbidden in production releases. ")
    containers = list(pod_spec.get("containers") or []) + list(pod_spec.get("initContainers") or [])
    if not containers:
        raise HTTPException(status_code=422, detail="The YAML requires at least one container. ")
    for container in containers:
        if not isinstance(container, dict) or not container.get("name") or not container.get("image"):
            raise HTTPException(status_code=422, detail="Every container must include name and image. ")
        if not _image_is_immutable(str(container.get("image"))):
            raise HTTPException(status_code=422, detail=f"容器 {container.get('name')} 必须使用不可变镜像 tag 或 sha256 digest. ")
        security = container.get("securityContext") or {}
        if security.get("privileged") or security.get("allowPrivilegeEscalation") is True:
            raise HTTPException(status_code=422, detail=f"容器 {container.get('name')} 禁止 privileged/allowPrivilegeEscalation. ")
        add_caps = set(((security.get("capabilities") or {}).get("add")) or [])
        if add_caps & {"SYS_ADMIN", "NET_ADMIN", "SYS_PTRACE", "ALL"}:
            raise HTTPException(status_code=422, detail=f"容器 {container.get('name')} 请求了禁止的 Linux capability. ")
    safe_manifest = {
        "apiVersion": "apps/v1",
        "kind": kind,
        "metadata": {
            "name": name,
            "namespace": namespace,
            "labels": metadata.get("labels") or {},
            "annotations": metadata.get("annotations") or {},
        },
        "spec": spec,
    }
    validation = {
        "policy": "ProductionWorkloadManifest/v1",
        "kind": kind,
        "name": name,
        "namespace": namespace,
        "containers": len(containers),
        "immutable_images": True,
        "privileged": False,
        "host_path": False,
        "digest": hashlib.sha256(yaml.safe_dump(safe_manifest, sort_keys=True).encode()).hexdigest()[:16],
    }
    return safe_manifest, validation


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _percent(value: Any, digits: int = 1) -> str:
    return f"{_safe_float(value) * 100:.{digits}f}%"


def _risk_label(score: Any) -> str:
    value = _safe_float(score)
    if value >= 0.82:
        return "Critical"
    if value >= 0.62:
        return "High"
    if value >= 0.38:
        return "Medium"
    return "Low"


def _release_strategy_text(gate: dict[str, Any]) -> str:
    strategy = gate.get("selected_strategy") or {}
    if strategy:
        return (
            f"建议灰度首批 {_percent(strategy.get('first_ratio'))}, 每批最多增加 {_percent(strategy.get('step_ratio'))}, "
            f"最高不超过 {_percent(strategy.get('max_ratio'))}; 每批观察 {strategy.get('observation_window_min', 20)} 分钟, "
            f"预计 {strategy.get('batches', 1)} 批完成. "
        )
    envelope = gate.get("safety_envelope") or {}
    return (
        "当前没有候选灰度策略落入安全包络. 建议先只做 1% 以内人工灰度或影子验证, "
        f"并把首批比例压到 {_percent(envelope.get('first_ratio_limit', 0.01))} 以下, "
        "待错误率, P99, 重启和下游错误稳定后再重新判定. "
    )


def _blast_text(gate: dict[str, Any]) -> str:
    blast = gate.get("blast_radius") or {}
    radius = blast.get("blast_radius") or {}
    services = len(radius.get("impacted_services") or [])
    pods = len(radius.get("impacted_pods") or [])
    dependencies = len(radius.get("related_dependencies") or [])
    paths = len(radius.get("critical_paths") or [])
    return (
        f"影响等级 {blast.get('impact_level', 'unknown')}, 放大系数 {blast.get('amplification_factor', 0)}, "
        f"关键路径 {paths} 条; 预计影响服务 {services} 个, Pod {pods} 个, 共享依赖 {dependencies} 个. "
    )


def _release_images(payload: dict[str, Any], manifest: dict[str, Any] | None) -> list[str]:
    images: list[str] = []
    if payload.get("image"):
        images.append(str(payload["image"]))
    pod_spec = (((manifest or {}).get("spec") or {}).get("template") or {}).get("spec") or {}
    for container in list(pod_spec.get("containers") or []) + list(pod_spec.get("initContainers") or []):
        if isinstance(container, dict) and container.get("image"):
            images.append(str(container["image"]))
    seen = set()
    return [image for image in images if not (image in seen or seen.add(image))]


def _scanner_risk_level(scan: dict[str, Any]) -> str:
    critical = int(_safe_float(scan.get("critical") or scan.get("critical_count") or scan.get("critical_vulnerabilities")))
    high = int(_safe_float(scan.get("high") or scan.get("high_count") or scan.get("high_vulnerabilities")))
    if critical > 0:
        return "critical"
    if high > 0:
        return "high"
    return str(scan.get("risk_level") or scan.get("severity") or "low").lower()


async def _scan_release_images(images: list[str]) -> dict[str, Any]:
    if not images:
        return {"status": "not_applicable", "summary": "No image change was found this time. ", "images": []}
    scanner_url = os.getenv("IMAGE_SECURITY_SCAN_URL", "").strip()
    if not scanner_url:
        return {
            "status": "not_configured",
            "summary": "No image scanning service is configured; immutable tag/digest and Workload security policy checks are done, but vulnerability database scanning was not performed. ",
            "images": images,
            "risk_level": "unknown",
        }
    try:
        verify = os.getenv("IMAGE_SECURITY_SCAN_VERIFY_SSL", "true").lower() not in {"0", "false", "no"}
        async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=4.0), verify=verify) as client:
            response = await client.post(scanner_url, json={"images": images})
            response.raise_for_status()
            data = response.json()
    except Exception as exc:
        return {
            "status": "degraded",
            "summary": f"镜像扫描服务暂时不可用: {type(exc).__name__}: {exc}. 本次只保留离线安全校验结果. ",
            "images": images,
            "risk_level": "unknown",
        }
    if isinstance(data, dict):
        risk_level = _scanner_risk_level(data)
        return {
            "status": str(data.get("status") or "ok"),
            "summary": str(data.get("summary") or data.get("message") or f"镜像扫描完成, 风险等级 {risk_level}. "),
            "images": data.get("images") or images,
            "risk_level": risk_level,
            "critical": data.get("critical") or data.get("critical_count") or 0,
            "high": data.get("high") or data.get("high_count") or 0,
            "raw": data,
        }
    return {"status": "ok", "summary": "Image scan completed. ", "images": images, "risk_level": "unknown", "raw": data}


def _image_report(payload: dict[str, Any], manifest_validation: dict[str, Any] | None, image_scan: dict[str, Any] | None) -> str:
    scan = image_scan or {}
    scan_summary = scan.get("summary")
    if payload.get("change_channel") == "emergency_recovery" and payload.get("emergency_action") == "restart_component":
        return "This is a controlled restart and does not change the image; the current image and generation will be recorded before execution. "
    image = payload.get("image")
    if manifest_validation:
        return (
            f"YAML 已通过生产安全校验, 包含 {manifest_validation.get('containers', 0)} 个容器, "
            f"镜像均为不可变版本, 未发现 privileged, hostPath 或高危 capability; 校验指纹 {manifest_validation.get('digest')}. "
            f"{' ' + scan_summary if scan_summary else ''}"
        )
    if image:
        return (
            f"镜像 {image} 已通过不可变版本检查. 未提交完整 YAML 时, 平台只能校验镜像格式, "
            "建议补充期望状态 YAML 以检查探针, 资源限制, ServiceAccount 和安全上下文. "
            f"{' ' + scan_summary if scan_summary else ''}"
        )
    return "No image change found; this change is mainly a configuration or Workload desired-state change. "


def _build_release_report(
    payload: dict[str, Any],
    gate: dict[str, Any],
    budget: dict[str, Any],
    manifest_validation: dict[str, Any] | None,
    image_scan: dict[str, Any] | None,
) -> dict[str, Any]:
    """Generate a release risk summary for operators to read; do not output code snippets. """
    risk = gate.get("risk") or {}
    envelope = gate.get("safety_envelope") or {}
    verdict = str(gate.get("verdict") or "manual_review")
    is_emergency = payload.get("change_channel") == "emergency_recovery"
    budget_state = budget.get("state", "unknown")
    diff_risk = _safe_float(risk.get("diff_risk"))
    amp = _safe_float(risk.get("amplification_factor"))
    decision_map = {
        "pass": "Allow the canary to proceed as recommended",
        "hold": "Pause canary expansion and keep observing",
        "rollback": "Rollback boundary triggered",
        "blocked": "Block routine releases",
        "manual_approval": "Requires human review, then canary at a minimal percentage",
        "manual_review": "Requires human review",
        "emergency_review": "Emergency fix requires human review before execution",
    }
    short_risks = [
        f"短期可能出现 rollout 卡住, Ready 副本不足, 错误率上升或 P99 延迟抬升; 当前差分风险 {_risk_label(diff_risk)} ({diff_risk:.2f}). ",
        f"拓扑放大系数 {amp:.2f}, 若关键路径上存在共享中间件或上游流量, 故障会被放大到依赖链路. ",
    ]
    if budget.get("freeze_changes") and not is_emergency:
        short_risks.insert(0, "The error budget is exhausted; routine releases will be frozen outright. ")
    if is_emergency:
        short_risks.insert(0, "Emergency fixes are only for restoring stability; if the fix fails, stop immediately and move to rollback or human takeover. ")
    long_risks = [
        "Without the complete YAML, the observation window, and rollback evidence, it will be hard to reconstruct later which configuration item caused the risk change. ",
        "If mutable image tags remain in use, or resource boundaries or readinessProbe are missing, future releases will be more prone to unpredictable failures. ",
    ]
    recommendations = [
        _release_strategy_text(gate),
        "During the rollout, focus on: error rate, P95/P99, Pod restarts, Ready replicas, CPU throttling, downstream errors, and shared dependencies such as Kafka/DB. ",
        "If any core metric crosses the pause threshold, stop expanding the canary; if it crosses the rollback threshold, execute rollback or the emergency fix channel. ",
    ]
    if verdict in {"blocked", "manual_approval", "manual_review"}:
        recommendations.insert(0, "Do not release to full traffic directly; complete the evidence first, or run only a small-traffic verification with human approval. ")
    if is_emergency:
        recommendations.insert(0, "Before execution, confirm the impact scope, rollback conditions, and verification criteria; after execution, the recovery criteria must be checked. ")
    evidence = [
        f"SLO 目标 {budget.get('target_percent', 99.9)}%, 错误预算状态 {budget_state}, 剩余预算 {_percent(budget.get('remaining_ratio'))}, 燃烧率 {budget.get('burn_rate', 0)}x. ",
        f"门禁算法 {((gate.get('algorithm') or {}).get('name') or 'SemanticGrayReleaseGate')}, 候选灰度策略 {len(gate.get('candidate_strategies') or [])} 个, 安全包络预算上限 {_percent(envelope.get('budget_cost_limit'))}. ",
        _blast_text(gate),
        _image_report(payload, manifest_validation, image_scan),
        gate.get("reason") or "The gate did not return a detailed reason; it has been handled as requiring human review. ",
    ]
    return {
        "headline": (
            f"{decision_map.get(verdict, '需要人工复核')}: {payload.get('service')} "
            f"{payload.get('workload_kind')}/{payload.get('workload_name')}"
        ),
        "risk_decision": (
            f"{decision_map.get(verdict, '需要人工复核')}. 风险等级 {_risk_label(max(diff_risk, amp / 3.0))}; "
            f"依据是错误预算, 灰度候选策略, 拓扑爆炸半径, 历史风险和当前观测差分. "
        ),
        "allowed_scope": _release_strategy_text(gate),
        "blast_radius": _blast_text(gate),
        "image_check": _image_report(payload, manifest_validation, image_scan),
        "image_scan": image_scan or {},
        "short_term_risks": short_risks,
        "long_term_risks": long_risks,
        "recommendations": recommendations,
        "evidence": evidence,
    }


def _actor(request: Request) -> str:
    return str(request.headers.get("x-auth-request-user") or request.headers.get("x-forwarded-user") or (request.client.host if request.client else "unknown"))[:120]


def _render_promql(query: str, release: dict[str, Any]) -> str:
    rendered = str(query or "")
    replacements = {
        "{service}": str(release.get("service") or ""),
        "{namespace}": str(release.get("namespace") or "default"),
        "{workload}": str(release.get("workload_name") or ""),
        "{cluster}": str(release.get("cluster") or "local"),
    }
    for token, value in replacements.items():
        rendered = rendered.replace(token, value.replace("\\", "\\\\").replace('"', '\\"'))
    return rendered


async def _prometheus_scalar(query: str) -> dict[str, Any]:
    base = os.getenv("PROMETHEUS_URL", "").strip().rstrip("/")
    if not base:
        return {"status": "unavailable", "error": "PROMETHEUS_URL is not configured"}
    if not query.strip():
        return {"status": "not_configured", "error": "PromQL is not configured"}
    try:
        verify = os.getenv("OUTBOUND_VERIFY_SSL", "true").lower() not in {"0", "false", "no"}
        async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=4.0), verify=verify) as client:
            response = await client.get(f"{base}/api/v1/query", params={"query": query})
            response.raise_for_status()
            payload = response.json()
        data = payload.get("data") or {}
        values = data.get("result") or []
        if data.get("resultType") == "scalar" and isinstance(values, list) and len(values) >= 2:
            value = float(values[1])
        elif isinstance(values, list) and values:
            samples = [
                float((item.get("value") or [None, "nan"])[1])
                for item in values
                if isinstance(item, dict) and isinstance(item.get("value"), list)
            ]
            finite = [item for item in samples if item == item and item not in {float("inf"), float("-inf")}]
            if not finite:
                raise ValueError("The Prometheus query returned no finite value")
            value = max(finite)
        else:
            raise ValueError("The Prometheus query returned no time series")
        return {"status": "ok", "value": value, "series": len(values) if isinstance(values, list) else 1}
    except Exception as exc:
        return {"status": "unavailable", "error": f"{type(exc).__name__}: {exc}"[:1000]}


async def _evaluate_progressive_analysis(
    store: ReliabilityStore,
    release: dict[str, Any],
) -> dict[str, Any]:
    objective = store.objective_for(
        str(release.get("service") or ""),
        str(release.get("cluster") or "local"),
        str(release.get("namespace") or "default"),
    )
    budget = evaluate_error_budget(objective)
    error_query = _render_promql(
        str(release.get("error_rate_promql") or os.getenv("GRAY_RELEASE_DEFAULT_ERROR_RATE_PROMQL", "")),
        release,
    )
    latency_query = _render_promql(
        str(release.get("latency_p99_promql") or os.getenv("GRAY_RELEASE_DEFAULT_P99_LATENCY_PROMQL", "")),
        release,
    )
    error_metric, latency_metric = await _scan_progressive_metrics(error_query, latency_query)
    max_error_rate = max(0.000001, float(release.get("max_error_rate") or 0.01))
    max_p99_ms = max(1.0, float(release.get("max_p99_latency_ms") or 1000.0))
    require_prometheus = os.getenv("GRAY_RELEASE_REQUIRE_PROMETHEUS", "true").lower() in {
        "1", "true", "yes", "on",
    }
    checks = {
        "error_rate": {
            **error_metric,
            "threshold": max_error_rate,
            "passed": (
                error_metric.get("status") == "ok"
                and float(error_metric.get("value") or 0.0) <= max_error_rate
            ),
        },
        "p99_latency_ms": {
            **latency_metric,
            "threshold": max_p99_ms,
            "required": bool(latency_query),
            "passed": (
                not latency_query
                or (
                    latency_metric.get("status") == "ok"
                    and float(latency_metric.get("value") or 0.0) <= max_p99_ms
                )
            ),
        },
    }
    metric_evidence_ready = (
        checks["error_rate"]["status"] == "ok"
        if require_prometheus else
        checks["error_rate"]["status"] in {"ok", "not_configured"}
    ) and (
        not latency_query or checks["p99_latency_ms"]["status"] == "ok"
    )
    abort = bool(
        budget.get("freeze_changes")
        or (
            checks["error_rate"]["status"] == "ok"
            and float(checks["error_rate"].get("value") or 0.0) > max_error_rate * 2.0
        )
        or (
            latency_query
            and checks["p99_latency_ms"]["status"] == "ok"
            and float(checks["p99_latency_ms"].get("value") or 0.0) > max_p99_ms * 1.5
        )
    )
    safe = bool(
        not abort
        and not budget.get("freeze_changes")
        and metric_evidence_ready
        and checks["error_rate"]["passed"]
        and checks["p99_latency_ms"]["passed"]
    )
    reasons: list[str] = []
    if budget.get("freeze_changes"):
        reasons.append(str(budget.get("freeze_reason") or "Error budget exhausted"))
    if checks["error_rate"]["status"] != "ok":
        reasons.append(
            "The error-rate PromQL returned no live value; the canary remains paused, and a missing metric will not be treated as success. "
        )
    elif not checks["error_rate"]["passed"]:
        reasons.append(
            f"错误率 {float(checks['error_rate']['value']):.6f} 超过门槛 {max_error_rate:.6f}. "
        )
    if latency_query and checks["p99_latency_ms"]["status"] != "ok":
        reasons.append("The P99 PromQL returned no live value. ")
    elif latency_query and not checks["p99_latency_ms"]["passed"]:
        reasons.append(
            f"P99 {float(checks['p99_latency_ms']['value']):.2f}ms 超过门槛 {max_p99_ms:.2f}ms. "
        )
    if safe:
        reasons.append("The live error rate, optional P99, and current error budget are all within the approved boundaries. ")
    return {
        "safe": safe,
        "abort": abort,
        "release_id": release.get("id"),
        "service": release.get("service"),
        "budget": budget,
        "metrics": checks,
        "metric_evidence_ready": metric_evidence_ready,
        "reasons": reasons,
        "gate_snapshot": {
            "verdict": (release.get("gate") or {}).get("verdict"),
            "risk": (release.get("gate") or {}).get("risk") or {},
            "blast_radius": (release.get("gate") or {}).get("blast_radius") or {},
        },
    }


async def _scan_progressive_metrics(
    error_query: str,
    latency_query: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    error_metric = await _prometheus_scalar(error_query)
    latency_metric = (
        await _prometheus_scalar(latency_query)
        if latency_query else
        {"status": "not_configured"}
    )
    return error_metric, latency_metric


def build_reliability_router(deps: ReliabilityDependencies) -> APIRouter:
    router = APIRouter(tags=["SRE reliability governance"])

    @router.get("/api/reliability/summary")
    async def reliability_summary():
        objectives = deps.store.objectives()
        budgets = [item["budget"] for item in objectives]
        return {
            "status": "ok",
            "objectives": objectives,
            "summary": {
                "total": len(budgets),
                "healthy": sum(1 for item in budgets if item["state"] == "healthy"),
                "at_risk": sum(1 for item in budgets if item["state"] == "at_risk"),
                "exhausted": sum(1 for item in budgets if item["state"] == "exhausted"),
                "changes_frozen": sum(1 for item in budgets if item["freeze_changes"]),
            },
            "policy": "When the budget is exhausted, new features and routine releases are frozen; only emergency changes that restore stability are allowed. ",
            "audit_storage": deps.store.storage_status(),
        }

    @router.post("/api/reliability/objectives")
    async def upsert_objective(req: ObjectiveRequest):
        try:
            return {"status": "ok", "objective": deps.store.upsert_objective(req.model_dump())}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/api/releases")
    async def list_releases():
        return {"status": "ok", "releases": deps.store.releases()}

    @router.get("/api/releases/{release_id}/analysis")
    async def release_analysis(release_id: str):
        """Read-only Argo AnalysisRun callback.

        Missing or unreachable telemetry is inconclusive, never successful.
        A hard SLO/SLI violation returns ``abort=true`` so Argo restores the
        stable ReplicaSet without waiting for an LLM decision.
        """
        release = deps.store.release(release_id)
        if not release:
            raise HTTPException(status_code=404, detail="The release request does not exist")
        analysis = await _evaluate_progressive_analysis(deps.store, release)
        deps.store.update_release(release_id, latest_analysis=analysis)
        return {"status": "ok", "data": analysis}

    @router.post("/api/releases")
    async def create_release(req: ReleaseRequest, request: Request):
        payload = req.model_dump()
        is_emergency = payload["change_channel"] == "emergency_recovery"
        if is_emergency:
            if payload["release_mode"] != "existing":
                raise HTTPException(status_code=422, detail="The emergency fix channel can only operate on existing Workloads; it cannot be used to release new applications. ")
            if payload["emergency_action"] not in {"rollback", "restore_config", "restart_component"}:
                raise HTTPException(status_code=422, detail="Choose to roll back to a stable version, restore configuration, or restart the faulty component. ")
            if len(payload["emergency_reason"].strip()) < 8:
                raise HTTPException(status_code=422, detail="An emergency fix requires failure symptoms, business impact, or recovery rationale, at least 8 characters. ")
        manifest = None
        manifest_validation = None
        if payload["manifest_yaml"].strip():
            manifest, manifest_validation = _validate_release_manifest(payload.pop("manifest_yaml"), payload)
            payload["workload_kind"] = manifest["kind"]
            payload["workload_name"] = manifest["metadata"]["name"]
            payload["namespace"] = manifest["metadata"]["namespace"]
            if payload["release_mode"] == "existing":
                payload["patch"] = {"spec": manifest["spec"]}
        elif payload["release_mode"] == "new":
            raise HTTPException(status_code=422, detail="Creating a new Workload requires submitting the complete YAML. ")
        elif not payload["workload_name"]:
            raise HTTPException(status_code=422, detail="Select an existing Workload, or switch to creating a new one and submit the YAML. ")
        elif not payload["image"] and not payload["patch"] and not (is_emergency and payload["emergency_action"] == "restart_component"):
            raise HTTPException(status_code=422, detail="An existing Workload release requires an immutable image, or the complete desired-state YAML to form an auditable change. ")
        if is_emergency and payload["emergency_action"] == "rollback" and not payload["image"]:
            raise HTTPException(status_code=422, detail="A rollback requires a verified last-stable image version or digest. ")
        if is_emergency and payload["emergency_action"] == "restore_config" and not (manifest or payload["patch"]):
            raise HTTPException(status_code=422, detail="Restoring accidentally deleted configuration requires submitting validated desired-state YAML. ")
        if is_emergency and payload["emergency_action"] == "restart_component":
            payload["image"] = ""
            payload["patch"] = {}
        if payload["image"]:
            if not _image_is_immutable(payload["image"]):
                raise HTTPException(status_code=422, detail="Production releases must use immutable image versions; latest/main/master/dev are forbidden. ")
            if not payload["container_name"]:
                raise HTTPException(status_code=422, detail="An image release must specify container_name. ")
        image_scan = await _scan_release_images(_release_images(payload, manifest))
        objective = deps.store.objective_for(payload["service"], payload["cluster"], payload["namespace"])
        budget = evaluate_error_budget(objective)
        runtime = {
            "remaining_budget": budget["remaining_ratio"],
            "budget_burn_rate": budget["burn_rate"],
            "runtime_pressure": min(1.0, budget["burn_rate"] / 4.0),
            "release_state": "frozen" if budget["freeze_changes"] else "pending",
        }
        change = {
            "target": f"{payload['workload_kind']}/{payload['workload_name']}",
            "kind": payload["workload_kind"],
            "summary": payload["change_summary"],
            "operator": (
                f"emergency_{payload['emergency_action']}"
                if is_emergency else
                "version_replace" if payload["image"] else "config_replace"
            ),
            "selected": {
                "id": f"{payload['cluster']}:{payload['namespace']}:{payload['workload_kind']}:{payload['workload_name']}",
                "type": "workload",
                "title": f"{payload['workload_kind']}/{payload['workload_name']}",
                "category": "application",
            },
        }
        try:
            gate = deps.gate_evaluator(change, payload["graph"], runtime, payload["history"], payload["candidates"], payload["observation"])
        except Exception as exc:
            gate = {
                "status": "degraded",
                "verdict": "manual_review",
                "action": "human_approval",
                "reason": f"风险门禁降级: {type(exc).__name__}: {exc}. 请人工核对拓扑, SLO 预算和回滚方案后再批准. ",
                "risk": {"risk_score": 0.62, "risk_level": "medium"},
                "algorithm": {"name": "SemanticGrayReleaseGate", "fallback": True},
            }
        if budget["freeze_changes"] and not is_emergency:
            gate = {
                **gate,
                "verdict": "blocked",
                "action": "freeze_change",
                "reason": budget["freeze_reason"],
            }
        elif _scanner_risk_level(image_scan) in {"critical", "high"} and not is_emergency:
            gate = {
                **gate,
                "verdict": "blocked",
                "action": "block_image_risk",
                "reason": f"镜像安全扫描未通过: {image_scan.get('summary') or image_scan.get('risk_level')}",
            }
        elif is_emergency:
            gate = {
                **gate,
                "verdict": "emergency_review",
                "action": "break_glass_approval",
                "reason": (
                    "紧急修复通道仅豁免错误预算冻结, 不豁免 YAML 安全校验, 人工审批, 审计和恢复验证. "
                    f" 动作: {payload['emergency_action']}; 理由: {payload['emergency_reason'].strip()}"
                ),
                "emergency": True,
            }
        status = "blocked" if gate.get("verdict") in {"blocked", "rollback"} else "awaiting_approval"
        release_report = _build_release_report(payload, gate, budget, manifest_validation, image_scan)
        progressive_delivery = {
            "enabled": bool(
                payload.get("release_mode") == "existing"
                and payload.get("change_channel") == "standard"
                and payload.get("workload_kind") == "Deployment"
            ),
            "engine": "ArgoRolloutsCanary/v1",
            "traffic_routing": "replica_weighted",
            "manual_full_promotion": True,
            "analysis_required": True,
            "analysis_evidence": (
                "configured"
                if payload.get("error_rate_promql") or os.getenv("GRAY_RELEASE_DEFAULT_ERROR_RATE_PROMQL", "")
                else "missing_error_rate_promql"
            ),
            "requested_strategy": gate.get("selected_strategy") or {},
        }
        try:
            release = deps.store.add_release({
                **payload,
                "manifest": manifest,
                "manifest_validation": manifest_validation,
                "status": status,
                "gate": gate,
                "report": release_report,
                "error_budget": budget,
                "progressive_delivery": progressive_delivery,
                "submitted_by": _actor(request),
                "emergency_audit": {
                    "enabled": is_emergency,
                    "action": payload["emergency_action"],
                    "reason": payload["emergency_reason"].strip(),
                    "budget_freeze_bypassed": bool(is_emergency and budget["freeze_changes"]),
                },
            })
        except OSError as exc:
            raise HTTPException(
                status_code=503,
                detail=(
                    "发布审计状态无法写入. 请检查 RELIABILITY_STORE_PATH 是否挂载为可写目录, "
                    f"当前错误: {type(exc).__name__}: {exc}"
                ),
            ) from exc
        return {"status": "ok", "release": release}

    @router.post("/api/releases/{release_id}/approve")
    async def approve_release(release_id: str, req: ApprovalRequest, request: Request):
        release = deps.store.release(release_id)
        if not release:
            raise HTTPException(status_code=404, detail="The release request does not exist")
        if not req.confirm:
            raise HTTPException(status_code=409, detail="The risk must be explicitly acknowledged before approval")
        is_emergency = release.get("change_channel") == "emergency_recovery"
        if (release.get("error_budget") or {}).get("freeze_changes") and not is_emergency:
            raise HTTPException(status_code=409, detail="The error budget is exhausted and releases are frozen; restore stability first, or use the separate emergency change process. ")
        if (release.get("gate") or {}).get("verdict") in {"blocked", "rollback"} and not is_emergency:
            raise HTTPException(status_code=409, detail="The release gate has blocked it; it cannot be approved")
        if is_emergency and len(req.comment.strip()) < 8:
            raise HTTPException(status_code=422, detail="Emergency fix approval requires a review comment of at least 8 characters. ")
        updated = deps.store.update_release(
            release_id,
            status="approved",
            approved_by=_actor(request),
            approval_comment=req.comment,
            break_glass_approved=is_emergency,
        )
        return {"status": "ok", "release": updated}

    @router.post("/api/releases/{release_id}/execute")
    async def execute_release(release_id: str, request: Request):
        release = deps.store.release(release_id)
        if not release:
            raise HTTPException(status_code=404, detail="The release request does not exist")
        if release.get("status") != "approved":
            raise HTTPException(status_code=409, detail="A release must first pass the gate and be approved by a human")
        if (release.get("error_budget") or {}).get("freeze_changes") and release.get("change_channel") != "emergency_recovery":
            raise HTTPException(status_code=409, detail="The error budget is exhausted; executing the release is forbidden")
        if (
            (release.get("progressive_delivery") or {}).get("enabled")
            and os.getenv("GRAY_RELEASE_ENABLED", "true").lower() not in {"1", "true", "yes", "on"}
        ):
            raise HTTPException(status_code=503, detail="GRAY_RELEASE_ENABLED=false; the Argo Rollouts canary release cannot be executed")
        job = await deps.submit_release(release, _actor(request))
        updated = deps.store.update_release(release_id, status="executing", ops_job_id=job.get("id"), execution=job)
        return {"status": "accepted", "release": updated, "job": job}

    @router.post("/api/releases/{release_id}/promote")
    async def promote_release(release_id: str, req: ApprovalRequest, request: Request):
        release = deps.store.release(release_id)
        if not release:
            raise HTTPException(status_code=404, detail="The release request does not exist")
        if release.get("status") != "canary_validated":
            raise HTTPException(status_code=409, detail="Only releases whose canary batches and AnalysisRun have all passed may request full promotion")
        if not req.confirm:
            raise HTTPException(status_code=409, detail="The full-rollout impact scope must be explicitly confirmed before promotion")
        analysis = await _evaluate_progressive_analysis(deps.store, release)
        if analysis.get("safe") is not True:
            deps.store.update_release(release_id, latest_analysis=analysis)
            raise HTTPException(status_code=409, detail={
                "message": "The live SRE gate before full promotion did not pass; the canary remains paused. ",
                "analysis": analysis,
            })
        actor = _actor(request)
        job = await deps.submit_release(
            {
                **release,
                "progressive_command": "promote",
                "approved_by": actor,
                "promotion_comment": req.comment,
            },
            actor,
        )
        updated = deps.store.update_release(
            release_id,
            status="promoting",
            promotion_approved_by=actor,
            promotion_comment=req.comment,
            promotion_ops_job_id=job.get("id"),
            latest_analysis=analysis,
        )
        return {"status": "accepted", "release": updated, "job": job}

    @router.post("/api/releases/{release_id}/abort")
    async def abort_release(release_id: str, req: ApprovalRequest, request: Request):
        release = deps.store.release(release_id)
        if not release:
            raise HTTPException(status_code=404, detail="The release request does not exist")
        if release.get("status") not in {"executing", "canary_validated", "promoting", "failed"}:
            raise HTTPException(status_code=409, detail="The current release state has no Argo Rollout that can be aborted")
        if not req.confirm:
            raise HTTPException(status_code=409, detail="Explicit confirmation is required before the canary can be aborted")
        actor = _actor(request)
        job = await deps.submit_release(
            {
                **release,
                "progressive_command": "abort",
                "approved_by": actor,
                "abort_comment": req.comment,
            },
            actor,
        )
        updated = deps.store.update_release(
            release_id,
            status="aborting",
            abort_approved_by=actor,
            abort_comment=req.comment,
            abort_ops_job_id=job.get("id"),
        )
        return {"status": "accepted", "release": updated, "job": job}

    return router
