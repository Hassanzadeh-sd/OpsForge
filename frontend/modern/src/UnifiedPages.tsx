import { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  BellRing,
  Bot,
  Boxes,
  BrainCircuit,
  CheckCircle2,
  ChevronRight,
  CircleDot,
  CloudCog,
  Database,
  Download,
  FileClock,
  Eye,
  Gauge,
  GitBranch,
  HardDrive,
  Layers3,
  LineChart,
  Loader2,
  MessageSquareText,
  Network,
  Plus,
  RefreshCcw,
  Search,
  Send,
  ServerCog,
  ShieldCheck,
  Sparkles,
  Square,
  TerminalSquare,
  Trash2,
  Upload,
  Workflow,
  X,
} from "lucide-react";
import { useAsync } from "./hooks/useAsync";
import { ApiState, adminAuthHeaders, apiDelete, apiGet, apiPost, asList as list, compactNumber, invalidateApiCache } from "./lib/api";
import { OpsPlanPanel } from "./components/OpsPlanPanel";

function timeText(value: string | undefined) {
  if (!value) return "-";
  try { return new Date(value).toLocaleString("zh-CN", { hour12: false }); } catch { return value; }
}

function SectionHead({ icon: Icon, title, meta, action }: { icon: any; title: string; meta?: string; action?: React.ReactNode }) {
  return <div className="section-head"><div><span><Icon size={16} />{title}</span>{meta && <small>{meta}</small>}</div>{action}</div>;
}

function StatusPill({ status, text }: { status: string; text?: string }) {
  const tone = /ok|up|connected|ready|enabled|healthy/i.test(status) ? "ok" : /disabled|not_configured|unknown/i.test(status) ? "muted" : "warn";
  return <span className={`status-pill ${tone}`}><i />{text || status}</span>;
}

function Empty({ text }: { text: string }) {
  return <div className="unified-empty"><CircleDot size={18} /><span>{text}</span></div>;
}

function Kpi({ label, value, detail, tone = "" }: { label: string; value: React.ReactNode; detail?: string; tone?: string }) {
  return <div className={`unified-kpi ${tone}`}><span>{label}</span><strong>{value}</strong>{detail && <small>{detail}</small>}</div>;
}

export function DashboardPage() {
  const [cluster, setCluster] = useState("all");
  const [selectedProblem, setSelectedProblem] = useState<any>(null);
  const [advice, setAdvice] = useState<ApiState<any>>({ loading: false });
  const [rancher, refreshRancher] = useAsync<any>(() => apiGet("/api/rancher/status"), []);
  const [inventory, refreshInventory] = useAsync<any>(() => apiGet("/api/rancher/inventory").catch(() => apiGet("/api/dashboard")), []);
  const [metrics, refreshMetrics] = useAsync<any>(() => apiGet(`/api/prometheus/summary?cluster=${encodeURIComponent(cluster)}`), [cluster]);
  const [health, refreshHealth] = useAsync<any>(() => apiGet("/api/health"), []);

  const clusters = list(rancher.data?.clusters);
  const selectedInventory = useMemo(() => {
    const items = list(inventory.data?.inventory);
    if (cluster === "all") return items;
    return items.filter((item: any) => cluster === item.cluster?.id || cluster === item.cluster?.name);
  }, [cluster, inventory.data]);
  const pods = selectedInventory.flatMap((item: any) => list(item.pods));
  const workloads = selectedInventory.flatMap((item: any) => list(item.workloads));
  const nodes = selectedInventory.flatMap((item: any) => list(item.nodes));
  const values = metrics.data?.values || {};
  const fallback = inventory.data?.pods && !inventory.data?.inventory;
  const summary = fallback ? inventory.data : {
    pods: { total: pods.length, running: pods.filter((pod: any) => pod.phase === "Running").length, failed: pods.filter((pod: any) => pod.issue || !pod.ready).length },
    nodes: { total: nodes.length, ready: nodes.filter((node: any) => node.ready).length },
  };
  const problems = pods.filter((pod: any) => pod.issue || (!pod.ready && pod.phase !== "Succeeded"));

  async function askForAdvice(pod: any) {
    setSelectedProblem(pod);
    setAdvice({ loading: true });
    try {
      const data = await apiPost<any>("/api/chat", {
        message: `Analyze, based on real cluster evidence, the Pod ${pod.name} cause of the anomaly and give concise handling suggestions. Current signals:${pod.issue?.reason || pod.phase || "NotReady"}`,
        cluster: pod.cluster || cluster,
        cluster_id: pod.cluster_id || pod.cluster || cluster,
        namespace: pod.namespace || "default",
        deployment: pod.workload_name || pod.workload?.name || "",
        workload_type: pod.workload_kind || pod.workload?.kind || "Workload",
        severity: pod.issue?.severity || "P2",
        auto_healing_enabled: false,
      });
      setAdvice({ loading: false, data });
    } catch (error: any) { setAdvice({ loading: false, error: error.message }); }
  }

  const refresh = () => { refreshRancher(); refreshInventory(); refreshMetrics(); refreshHealth(); };
  return (
    <div className="unified-page">
      <div className="page-commandbar">
        <div className="scope-control"><span>Monitoring scope</span><select value={cluster} onChange={(event) => setCluster(event.target.value)}><option value="all">All clusters</option>{clusters.map((item: any) => <option key={item.id} value={item.id}>{item.name || item.id}</option>)}</select></div>
        <button className="ghost" onClick={refresh}><RefreshCcw size={15} />Refresh</button>
      </div>
      <section className="kpi-grid six">
        <Kpi label="Cluster" value={cluster === "all" ? (rancher.data?.cluster_count || selectedInventory.length || 1) : 1} detail={rancher.data?.status || "local"} />
        <Kpi label="Pods" value={summary.pods?.total || 0} detail={`${summary.pods?.running || 0} Running`} />
        <Kpi label="Anomalies" value={summary.pods?.failed || problems.length || 0} detail="Not ready or running abnormally" tone={(summary.pods?.failed || problems.length) ? "danger" : "good"} />
        <Kpi label="CPU" value={`${Number(values.cpu_cores || 0).toFixed(2)} C`} detail={metrics.data?.source || "metrics"} />
        <Kpi label="Memory" value={`${(Number(values.memory_bytes || 0) / 1024 / 1024 / 1024).toFixed(2)} GiB`} detail="Working set" />
        <Kpi label="Node" value={summary.nodes?.total || nodes.length || 0} detail={`${summary.nodes?.ready || nodes.filter((node: any) => node.ready).length || 0} Ready`} />
      </section>
      <section className="unified-grid dashboard-grid">
        <div className="surface span-two">
          <SectionHead icon={AlertTriangle} title="Watch" meta={`${problems.length} live anomalies`} />
          {problems.length ? <div className="compact-list attention-scroll">{problems.map((pod: any) => <div className="compact-row attention-row" key={`${pod.cluster}-${pod.namespace}-${pod.name}`}><span className="resource-icon risk"><Boxes size={15} /></span><div><strong>{pod.name}</strong><small>{pod.cluster} / {pod.namespace} · {pod.issue?.reason || pod.phase || "NotReady"}</small></div><div className="attention-actions"><StatusPill status={pod.issue?.severity || "warning"} /><button className="row-icon-button" onClick={() => { setSelectedProblem(pod); setAdvice({ loading: false }); }} title="View anomaly details"><Eye size={14} /></button></div></div>)}</div> : <Empty text="No abnormal Pod" />}
        </div>
        <div className="surface">
          <SectionHead icon={Activity} title="Platform services" />
          <div className="service-matrix">{Object.entries(health.data?.services || {}).map(([name, value]: [string, any]) => <div key={name}><span>{name}</span><StatusPill status={value?.status || "unknown"} /></div>)}</div>
          {health.error && <div className="inline-error">{health.error}</div>}
        </div>
        {selectedProblem && <div className="surface span-three attention-detail">
          <SectionHead icon={Eye} title={selectedProblem.name} meta={`${selectedProblem.cluster || cluster} / ${selectedProblem.namespace || "default"}`} action={<button className="primary" onClick={() => askForAdvice(selectedProblem)} disabled={advice.loading}>{advice.loading ? <Loader2 className="spin" size={15} /> : <Sparkles size={15} />}AI Suggestions</button>} />
          <div className="attention-detail-grid"><div><span>Anomaly cause</span><strong>{selectedProblem.issue?.reason || selectedProblem.phase || "NotReady"}</strong></div><div><span>Container status</span><strong>{selectedProblem.ready ? "Ready" : "NotReady"} · restart {selectedProblem.restart_count || 0}</strong></div><div><span>Upstream workload</span><strong>{selectedProblem.workload_kind || selectedProblem.workload?.kind || "-"}/{selectedProblem.workload_name || selectedProblem.workload?.name || "-"}</strong></div></div>
          {advice.error && <div className="inline-error">{advice.error}</div>}
          {advice.data?.answer && <div className="attention-advice"><BrainCircuit size={17} /><p>{advice.data.answer}</p></div>}
        </div>}
        <div className="surface span-three">
          <SectionHead icon={Layers3} title="Workload health" meta={`${workloads.length} workloads`} />
          {workloads.length ? <div className="workload-strip">{workloads.slice(0, 12).map((item: any) => {
            const healthy = Number(item.ready_replicas || 0) >= Number(item.replicas || 0);
            return <div key={`${item.cluster}-${item.namespace}-${item.kind}-${item.name}`}><span>{item.kind}</span><strong>{item.name}</strong><small>{item.cluster}/{item.namespace}</small><StatusPill status={healthy ? "healthy" : "degraded"} text={`${item.ready_replicas || 0}/${item.replicas || 0}`} /></div>;
          })}</div> : <Empty text="Rancher has not yet returned a workload inventory" />}
        </div>
      </section>
    </div>
  );
}

export function ResourcesPage() {
  const [state, refresh] = useAsync<any>(() => apiGet("/api/rancher/inventory"), []);
  const [cluster, setCluster] = useState("all");
  const [namespace, setNamespace] = useState("all");
  const [kind, setKind] = useState<"pods" | "workloads" | "nodes">("pods");
  const [query, setQuery] = useState("");
  const inventory = list(state.data?.inventory);
  const clusters = list(state.data?.clusters);
  const scoped = cluster === "all" ? inventory : inventory.filter((item: any) => cluster === item.cluster?.id || cluster === item.cluster?.name);
  const namespaces = Array.from(new Set(scoped.flatMap((item: any) => list(item.namespaces).map((item: any) => item.name)))).sort();
  const rows = scoped.flatMap((item: any) => list(item[kind])).filter((item: any) => namespace === "all" || item.namespace === namespace).filter((item: any) => !query || JSON.stringify(item).toLowerCase().includes(query.toLowerCase()));

  return <div className="unified-page">
    <div className="page-commandbar resource-toolbar">
      <div className="segmented"><button className={kind === "pods" ? "active" : ""} onClick={() => setKind("pods")}>Pods</button><button className={kind === "workloads" ? "active" : ""} onClick={() => setKind("workloads")}>Workloads</button><button className={kind === "nodes" ? "active" : ""} onClick={() => setKind("nodes")}>Nodes</button></div>
      <select value={cluster} onChange={(event) => { setCluster(event.target.value); setNamespace("all"); }}><option value="all">All clusters</option>{clusters.map((item: any) => <option key={item.id} value={item.id}>{item.name || item.id}</option>)}</select>
      {kind !== "nodes" && <select value={namespace} onChange={(event) => setNamespace(event.target.value)}><option value="all">All Namespace</option>{namespaces.map((item) => <option key={item} value={item}>{item}</option>)}</select>}
      <label className="search-field"><Search size={15} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Filter resources" /></label>
      <button className="ghost" onClick={refresh}><RefreshCcw size={15} /></button>
    </div>
    <div className="surface resource-surface">
      <SectionHead icon={kind === "nodes" ? ServerCog : Boxes} title={kind === "pods" ? "Pod Inventory" : kind === "workloads" ? "Workload Inventory" : "Node Inventory"} meta={`${rows.length} resources`} />
      {state.error && <div className="inline-error">{state.error}</div>}
      {rows.length ? <div className="resource-table"><div className="resource-table-head"><span>Name</span><span>Location</span><span>Type / Status</span><span>Health</span></div>{rows.slice(0, 200).map((item: any, index: number) => {
        const healthy = kind === "nodes" ? item.ready : kind === "workloads" ? Number(item.ready_replicas || 0) >= Number(item.replicas || 0) : item.ready || item.phase === "Succeeded";
        return <div className="resource-table-row" key={`${item.cluster}-${item.namespace}-${item.name}-${index}`}><div><strong>{item.name}</strong><small>{item.workload_kind && item.workload_name ? `${item.workload_kind}/${item.workload_name}` : item.kind || ""}</small></div><span>{item.cluster || "-"}<small>{item.namespace || "global"}</small></span><span>{item.kind || item.phase || "Node"}<small>{kind === "workloads" ? `${item.ready_replicas || 0}/${item.replicas || 0} ready` : item.issue?.reason || ""}</small></span><StatusPill status={healthy ? "healthy" : "degraded"} /></div>;
      })}</div> : !state.loading && <Empty text="No resources in the current filter scope" />}
    </div>
  </div>;
}

export function InfrastructurePage({
  activeModelId = "",
  initialResourceType = "all",
  fixedResourceType = false,
  entryMode = "inventory",
}: {
  activeModelId?: string;
  initialResourceType?: string;
  fixedResourceType?: boolean;
  entryMode?: "inventory" | "operate" | "inspect";
}) {
  const [resourceType, setResourceType] = useState(initialResourceType);
  const [resourceId, setResourceId] = useState("");
  const [selectedFindingId, setSelectedFindingId] = useState("");
  const [providers, refreshProviders] = useAsync<any>(() => apiGet("/api/infrastructure/providers").catch(() => ({ catalog: [], resources: [], summary: {} })), []);
  const [resources, refreshResources] = useAsync<any>(() => apiGet(`/api/infrastructure/resources?resource_type=${encodeURIComponent(resourceType)}`).catch(() => ({ resources: [] })), [resourceType]);
  const [scan, setScan] = useState<ApiState<any>>({ loading: false });
  const catalog = list(providers.data?.catalog);
  const resourceRows = list(resources.data?.resources || providers.data?.resources);
  const scopedResources = resourceType === "all" ? resourceRows : resourceRows.filter((item: any) => item.type === resourceType);
  const selectedResource = resourceRows.find((item: any) => item.id === resourceId);
  const findings = list(scan.data?.findings);
  const selectedFinding = findings.find((item: any) => item.id === selectedFindingId) || findings[0];
  const selectedPlan = selectedFinding?.ops_plan;
  const summary = scan.data?.summary || {};
  const providerCatalog = list(providers.data?.provider_catalog);
  const discoveryAdapters = list(providers.data?.adapters);

  useEffect(() => {
    if (fixedResourceType) {
      setResourceType(initialResourceType);
      setResourceId("");
      setSelectedFindingId("");
      setScan({ loading: false });
    }
  }, [fixedResourceType, initialResourceType]);

  async function runScan() {
    setScan({ loading: true });
    setSelectedFindingId("");
    try {
      const data = await apiPost<any>("/api/infrastructure/scan", {
        resource_type: resourceType,
        resource_id: resourceId,
        model_profile_id: activeModelId,
        production_mode: true,
        include_probe: true,
      });
      setScan({ loading: false, data });
      const first = list(data.findings)[0];
      if (first?.id) setSelectedFindingId(first.id);
    } catch (error: any) {
      setScan({ loading: false, error: error.message });
    }
  }

  function refreshAll() {
    refreshProviders();
    refreshResources();
  }

  return <div className="unified-page infrastructure-page">
    <div className="page-commandbar infrastructure-toolbar">
      <div className="scope-control"><span>Resource type</span><select value={resourceType} disabled={fixedResourceType} onChange={(event) => { setResourceType(event.target.value); setResourceId(""); }}><option value="all">All infrastructure</option>{catalog.map((item: any) => <option key={item.id} value={item.id}>{item.name || item.id}</option>)}</select></div>
      <div className="scope-control"><span>Target resource</span><select value={resourceId} onChange={(event) => setResourceId(event.target.value)}><option value="">All resources of this type</option>{scopedResources.map((item: any) => <option key={item.id} value={item.id}>{item.name || item.id}</option>)}</select></div>
      <button className="primary" onClick={runScan} disabled={scan.loading}>{scan.loading ? <Loader2 className="spin" size={15} /> : <Search size={15} />}{entryMode === "operate" ? "Read risks and generate a plan" : "AI SRE Inspection"}</button>
      <button className="ghost" onClick={refreshAll}><RefreshCcw size={15} />Refresh</button>
    </div>
    <section className="kpi-grid six">
      <Kpi label="Onboarded resources" value={providers.data?.summary?.total || resourceRows.length || 0} detail={providers.data?.summary?.configured ? "Configured Provider" : "Awaiting connection"} />
      <Kpi label="Database" value={providers.data?.summary?.by_type?.database || 0} detail="MySQL / Oracle / Redis" />
      <Kpi label="Virtual machine" value={providers.data?.summary?.by_type?.virtual_machine || 0} detail="VMware / ECS / Linux" />
      <Kpi label="Middleware" value={providers.data?.summary?.by_type?.middleware || 0} detail="Kafka / MQ / ELK" />
      <Kpi label="Network" value={providers.data?.summary?.by_type?.network || 0} detail="Switching / Routing / DNS / LB" />
      <Kpi label="This anomaly" value={summary.total || 0} detail={`${summary.p1 || 0} P1 · ${summary.p2 || 0} P2`} tone={summary.total ? "danger" : "good"} />
      <Kpi label="Controlled executor" value={providers.data?.summary?.action_webhook_configured ? "Ready" : "Pending configuration"} detail="External changes Webhook" tone={providers.data?.summary?.action_webhook_configured ? "good" : ""} />
    </section>
    <section className="surface domestic-provider-surface">
      <SectionHead icon={CloudCog} title="Domestic full-stack adapter matrix" meta={`${providerCatalog.length} types of Provider · ${discoveryAdapters.length} read-only discovery adapters`} />
      <div className="domestic-provider-grid">
        {providerCatalog.map((item: any) => <article key={item.id} className={item.recommended ? "recommended" : ""}>
          <div><span className="resource-icon"><CloudCog size={15} /></span><strong>{item.name}</strong>{item.recommended && <StatusPill status="recommended" text="Primary cloud" />}</div>
          <small>{item.kind}</small>
          <p>{list(item.products).join(" · ")}</p>
        </article>)}
      </div>
      <div className="infra-contract-strip">
        <span><b>Inventory push</b><code>POST /api/infrastructure/resources/sync</code></span>
        <span><b>Read-only discovery</b><code>POST /api/infrastructure/discover</code></span>
        <span><b>Inspection</b><code>POST /api/infrastructure/scan</code></span>
        <span><b>Controlled change</b><code>OpsJob → Approval → Webhook → Verify</code></span>
      </div>
      <div className="quiet-note"><ShieldCheck size={14} />Cloud credentials are resolved only from server-side Secret/env references; inventory and discovery requests do not accept plaintext AccessKey, Token or passwords.</div>
    </section>
    <section className="unified-grid infrastructure-grid">
      <div className="surface">
        <SectionHead icon={CloudCog} title="Provider Catalog" meta="K8s -external full-stack resource entry" />
        <div className="infra-provider-list">
          {catalog.map((item: any) => <article key={item.id}>
            <span className="resource-icon">{item.id === "database" ? <Database size={15} /> : item.id === "virtual_machine" ? <ServerCog size={15} /> : item.id === "storage" ? <HardDrive size={15} /> : item.id === "network" ? <Network size={15} /> : <CloudCog size={15} />}</span>
            <div><strong>{item.name}</strong><p>{item.description}</p><small>{list(item.typical_actions).slice(0, 4).join(" · ")}</small></div>
          </article>)}
        </div>
      </div>
      <div className="surface span-two">
        <SectionHead icon={Layers3} title="Resource inventory" meta={`${scopedResources.length} resources`} />
        {resources.error && <div className="inline-error">{resources.error}</div>}
        {scopedResources.length ? <div className="infra-resource-grid">{scopedResources.slice(0, 60).map((item: any) => <button className={resourceId === item.id ? "selected" : ""} key={item.id} onClick={() => setResourceId(item.id)}>
          <span className="resource-icon">{item.type === "database" ? <Database size={15} /> : item.type === "virtual_machine" ? <ServerCog size={15} /> : item.type === "storage" ? <HardDrive size={15} /> : item.type === "network" ? <Network size={15} /> : <CloudCog size={15} />}</span>
          <div><strong>{item.name || item.id}</strong><small>{item.type} · {item.provider || item.subtype} · {item.cluster || "external"}</small><small>{item.business_service || item.owner || item.endpoint || item.host || "No bound business service"}</small></div>
          <StatusPill status={item.actions_enabled ? "actions" : "read-only"} text={item.actions_enabled ? "Change requests allowed" : "Read-only diagnostics"} />
        </button>)}</div> : <div className="infra-config-guide">
          <Database size={22} />
          <div><strong>Not yet connected: K8s -external resources</strong><p>In ConfigMap , configure <code>INFRASTRUCTURE_RESOURCES_JSON</code> or each domain's targets (including <code>NETWORK_TARGETS_JSON</code>)database, VM, middleware, storage, cloud and network resources will appear here automatically.</p></div>
        </div>}
      </div>
      <div className="surface">
        <SectionHead icon={AlertTriangle} title="Anomaly queue" meta={`${findings.length} findings`} />
        {scan.error && <div className="inline-error">{scan.error}</div>}
        {scan.loading && <Empty text="Probing resources, reading metrics and letting AI SRE generate a dry run" />}
        {!scan.loading && findings.length ? <div className="infra-finding-list">{findings.map((item: any) => <button className={selectedFinding?.id === item.id ? "selected" : ""} key={item.id} onClick={() => setSelectedFindingId(item.id)}>
          <StatusPill status={item.severity || "P2"} />
          <strong>{item.title}</strong>
          <small>{item.resource_type}/{item.resource_id}</small>
          <p>{item.summary}</p>
        </button>)}</div> : !scan.loading && <Empty text={providers.data?.summary?.configured ? "Click AI SRE Shows anomalies and executable dry runs after inspection" : "Configure resources first Provider, , then run a full-stack inspection"} />}
      </div>
      <div className="surface span-two infra-plan-shell">
        <SectionHead icon={BrainCircuit} title="AI SRE Ops dry run" meta={selectedResource ? `${selectedResource.type}/${selectedResource.name}` : selectedPlan?.target || "waiting"} />
        {selectedPlan ? <OpsPlanPanel plan={selectedPlan} /> : <div className="infra-config-guide">
          <ShieldCheck size={22} />
          <div><strong>The execution boundary is already reserved</strong><p>Real changes to databases, VMs, middleware, storage, cloud and network are all submitted to <code>INFRASTRUCTURE_ACTION_WEBHOOK_URL</code>. Executors integrate with specialized platforms; the page retains approval, audit, read-after-write and recovery verification.</p></div>
        </div>}
      </div>
    </section>
  </div>;
}

const HARNESS_PLUGIN_TEMPLATES = {
  database: `apiVersion: opsforge.io/v1alpha1
kind: HarnessPlugin
metadata:
  name: team.database-provider
  version: 1.0.0
  description: Database inventory, evidence and recovery verification provider.
spec:
  scope: global
  priority: 50
  provides:
    - {name: inventory.database, version: 1.0.0}
    - {name: evidence.database, version: 1.0.0}
    - {name: verification.database, version: 1.0.0}
  requires:
    - {name: session.events, constraint: ">=1.0,<2"}
  events:
    - {name: inventory/discovered, mode: observe}
  permissions: [service:provide, inventory:read, evidence:read, events:publish, ops:propose, ui:contribute]
  runtime: {type: declarative}
  config: {adapter_contract: database/v1}
  ui: {group: database, title: Database SRE Provider}
`,
  virtual_machine: `apiVersion: opsforge.io/v1alpha1
kind: HarnessPlugin
metadata:
  name: team.vm-provider
  version: 1.0.0
  description: VM inventory, evidence and recovery verification provider.
spec:
  scope: global
  priority: 50
  provides:
    - {name: inventory.virtual-machine, version: 1.0.0}
    - {name: evidence.virtual-machine, version: 1.0.0}
    - {name: verification.virtual-machine, version: 1.0.0}
  requires:
    - {name: session.events, constraint: ">=1.0,<2"}
  events:
    - {name: inventory/discovered, mode: observe}
  permissions: [service:provide, inventory:read, evidence:read, events:publish, ops:propose, ui:contribute]
  runtime: {type: declarative}
  config: {adapter_contract: virtual-machine/v1}
  ui: {group: virtual-machine, title: VM SRE Provider}
`,
  storage: `apiVersion: opsforge.io/v1alpha1
kind: HarnessPlugin
metadata:
  name: team.storage-provider
  version: 1.0.0
  description: Storage inventory, evidence and recovery verification provider.
spec:
  scope: global
  priority: 50
  provides:
    - {name: inventory.storage, version: 1.0.0}
    - {name: evidence.storage, version: 1.0.0}
    - {name: verification.storage, version: 1.0.0}
  requires:
    - {name: session.events, constraint: ">=1.0,<2"}
  events:
    - {name: inventory/discovered, mode: observe}
  permissions: [service:provide, inventory:read, evidence:read, events:publish, ops:propose, ui:contribute]
  runtime: {type: declarative}
  config: {adapter_contract: storage/v1}
  ui: {group: storage, title: Storage SRE Provider}
`,
};

type PluginDomain = "common" | "kubernetes" | "database" | "virtual_machine" | "storage" | "middleware" | "cloud" | "network";

const PLUGIN_DOMAIN_LABELS: Record<PluginDomain, string> = {
  common: "Shared",
  kubernetes: "Kubernetes",
  database: "Database",
  virtual_machine: "VM / Host",
  storage: "Storage",
  middleware: "Middleware",
  cloud: "Cloud resources",
  network: "Network",
};

type PluginDraft = {
  domain: PluginDomain;
  id: string;
  version: string;
  title: string;
  description: string;
  scope: string;
  priority: number;
  provides: string;
  requires: string;
  eventName: string;
};

const PLUGIN_DRAFT_PRESETS: Record<PluginDraft["domain"], PluginDraft> = {
  common: {
    domain: "common", id: "team.shared-evidence", version: "1.0.0", title: "Shared SRE Capability",
    description: "Shared evidence, policy or telemetry capability for every domain Agent.", scope: "global", priority: 50,
    provides: "evidence.shared", requires: "session.events", eventName: "session/event",
  },
  kubernetes: {
    domain: "kubernetes", id: "team.kubernetes-provider", version: "1.0.0", title: "Kubernetes SRE Provider",
    description: "Kubernetes inventory, evidence and recovery verification provider.", scope: "global", priority: 50,
    provides: "inventory.kubernetes\nevidence.kubernetes\nverification.kubernetes", requires: "session.events", eventName: "inventory/discovered",
  },
  database: {
    domain: "database", id: "team.database-provider", version: "1.0.0", title: "Database SRE Provider",
    description: "Database inventory, evidence and recovery verification provider.", scope: "global", priority: 50,
    provides: "inventory.database\nevidence.database\nverification.database", requires: "session.events", eventName: "inventory/discovered",
  },
  virtual_machine: {
    domain: "virtual_machine", id: "team.vm-provider", version: "1.0.0", title: "VM SRE Provider",
    description: "VM inventory, evidence and recovery verification provider.", scope: "global", priority: 50,
    provides: "inventory.virtual-machine\nevidence.virtual-machine\nverification.virtual-machine", requires: "session.events", eventName: "inventory/discovered",
  },
  storage: {
    domain: "storage", id: "team.storage-provider", version: "1.0.0", title: "Storage SRE Provider",
    description: "Storage inventory, evidence and recovery verification provider.", scope: "global", priority: 50,
    provides: "inventory.storage\nevidence.storage\nverification.storage", requires: "session.events", eventName: "inventory/discovered",
  },
  middleware: {
    domain: "middleware", id: "team.middleware-provider", version: "1.0.0", title: "Middleware SRE Provider",
    description: "Middleware inventory, evidence and recovery verification provider.", scope: "global", priority: 50,
    provides: "inventory.middleware\nevidence.middleware\nverification.middleware", requires: "session.events", eventName: "inventory/discovered",
  },
  cloud: {
    domain: "cloud", id: "team.cloud-provider", version: "1.0.0", title: "Cloud SRE Provider",
    description: "Cloud resource inventory, evidence and recovery verification provider.", scope: "global", priority: 50,
    provides: "inventory.cloud\nevidence.cloud\nverification.cloud", requires: "session.events", eventName: "inventory/discovered",
  },
  network: {
    domain: "network", id: "team.network-provider", version: "1.0.0", title: "Network SRE Provider",
    description: "Network inventory, evidence and recovery verification provider.", scope: "global", priority: 50,
    provides: "inventory.network\nevidence.network\nverification.network", requires: "session.events", eventName: "inventory/discovered",
  },
};

function pluginDraftYaml(draft: PluginDraft) {
  const provides = draft.provides.split(/[\n,]/).map((item) => item.trim()).filter(Boolean);
  const requires = draft.requires.split(/[\n,]/).map((item) => item.trim()).filter(Boolean);
  const lines = [
    "apiVersion: opsforge.io/v1alpha1",
    "kind: HarnessPlugin",
    "metadata:",
    ` name: ${draft.id.trim() || "team.new-provider"}`,
    ` version: ${draft.version.trim() || "1.0.0"}`,
    ` description: ${JSON.stringify(draft.description.trim() || "Team SRE provider.")}`,
    "spec:",
    ` category: ${draft.domain === "common" ? "shared" : "domain"}`,
    ` domains: [${draft.domain === "virtual_machine" ? "virtual-machine" : draft.domain}]`,
    ` agents: [${draft.domain === "common" ? "all" : draft.domain === "virtual_machine" ? "virtual-machine" : draft.domain}]`,
    ` scope: ${draft.scope.trim() || "global"}`,
    ` priority: ${Number.isFinite(draft.priority) ? draft.priority : 50}`,
    " provides:",
    ...(provides.length ? provides.map((service) => ` - {name: ${service}, version: ${draft.version.trim() || "1.0.0"}}`) : [" []"]),
    " requires:",
    ...(requires.length ? requires.map((service) => ` - {name: ${service}, constraint: \">=1.0,<2\"}`) : [" []"]),
    " events:",
    ` - {name: ${draft.eventName.trim() || "inventory/discovered"}, mode: observe}`,
    " permissions: [service:provide, inventory:read, evidence:read, events:publish, ops:propose, ui:contribute]",
    " runtime: {type: declarative}",
    ` config: {adapter_contract: ${draft.domain.replace("_", "-")}/v1}`,
    ` ui: {group: ${draft.domain.replace("_", "-")}, title: ${JSON.stringify(draft.title.trim() || draft.id)}}`,
    "",
  ];
  return lines.join("\n");
}

function draftFromPlugin(plugin: any): PluginDraft {
  const rawDomain = String(list(plugin?.domains)[0] || plugin?.ui?.group || plugin?.id || "").toLowerCase();
  const domain: PluginDomain = rawDomain.includes("common") || plugin?.category === "shared" ? "common"
    : rawDomain.includes("kubernetes") ? "kubernetes"
    : rawDomain.includes("storage") ? "storage"
    : rawDomain.match(/vm|virtual/) ? "virtual_machine"
    : rawDomain.includes("middleware") ? "middleware"
    : rawDomain.includes("cloud") ? "cloud"
    : rawDomain.includes("network") ? "network" : "database";
  const preset = PLUGIN_DRAFT_PRESETS[domain];
  return {
    ...preset,
    id: String(plugin?.id || preset.id).replace(/^opsforge\./, "team."),
    version: String(plugin?.version || "1.0.0"),
    title: String(plugin?.ui?.title || plugin?.description || preset.title),
    description: String(plugin?.description || preset.description),
    scope: String(plugin?.scope || "global"),
    priority: Number(plugin?.priority || 50),
    provides: list(plugin?.provides).join("\n") || preset.provides,
    requires: list(plugin?.requires).join("\n") || preset.requires,
    eventName: String(list(plugin?.events)[0] || preset.eventName),
  };
}

function HarnessConsole({ capabilities, refreshCapabilities }: { capabilities: any; refreshCapabilities: () => void }) {
  const [view, setView] = useState<"runtime" | "services" | "author" | "sessions" | "security">("runtime");
  const [selectedProfile, setSelectedProfile] = useState("");
  const [selectedSession, setSelectedSession] = useState("");
  const [sessionMode, setSessionMode] = useState<"events" | "trace">("trace");
  const [traceSearch, setTraceSearch] = useState("");
  const [pluginDomainFilter, setPluginDomainFilter] = useState<"all" | PluginDomain>("all");
  const [pluginSearch, setPluginSearch] = useState("");
  const [composerOpen, setComposerOpen] = useState(false);
  const [composerMode, setComposerMode] = useState<"create" | "import">("create");
  const [pluginDraft, setPluginDraft] = useState<PluginDraft>(() => ({ ...PLUGIN_DRAFT_PRESETS.database }));
  const [pluginSource, setPluginSource] = useState(() => HARNESS_PLUGIN_TEMPLATES.database);
  const [pluginGoal, setPluginGoal] = useState("");
  const [pluginGeneration, setPluginGeneration] = useState<ApiState<any>>({ loading: false });
  const [selectedPluginId, setSelectedPluginId] = useState("");
  const [addToProfile, setAddToProfile] = useState(true);
  const [validation, setValidation] = useState<ApiState<any>>({ loading: false });
  const [action, setAction] = useState<ApiState<any>>({ loading: false });
  const [profiles, refreshProfiles] = useAsync<any>(() => apiGet("/api/harness/profiles"), []);
  const [sessions, refreshSessions] = useAsync<any>(() => apiGet("/api/harness/sessions?limit=80"), []);
  const [sessionEvents, refreshSessionEvents] = useAsync<any>(
    () => selectedSession ? apiGet(`/api/harness/sessions/${encodeURIComponent(selectedSession)}/events`) : Promise.resolve({ events: [], children: [] }),
    [selectedSession],
  );
  const [pluginDetail, refreshPluginDetail] = useAsync<any>(
    () => selectedPluginId ? apiGet(`/api/harness/plugins/${encodeURIComponent(selectedPluginId)}`) : Promise.resolve(undefined),
    [selectedPluginId],
  );
  const harness = capabilities?.harness || {};
  const composition = harness.composition || {};
  const profileRows = list(profiles.data?.profiles || composition.profiles);
  const sessionRows = list(sessions.data?.sessions);
  const runtimePluginRows = list(harness.plugins);
  const externalPackages = list(composition.packages);
  const pluginRows = useMemo(() => {
    const values = [...runtimePluginRows];
    for (const item of externalPackages) {
      if (!values.some((plugin: any) => plugin.id === item.id)) values.push({ ...item, status: item.package_status || "discovered" });
    }
    return values;
  }, [runtimePluginRows, externalPackages]);
  const pluginDomains = (plugin: any): string[] => {
    const explicit = list(plugin?.domains).map((item: any) => String(item).replace("_", "-"));
    if (explicit.length) return explicit;
    const group = String(plugin?.ui?.group || "").replace("_", "-");
    if (group) return [group];
    const value = `${plugin?.id || ""} ${list(plugin?.provides).join(" ")}`.toLowerCase();
    if (value.includes("kubernetes")) return ["kubernetes"];
    if (value.includes("database")) return ["database"];
    if (/virtual|\.vm|vm\./.test(value)) return ["virtual-machine"];
    if (value.includes("storage")) return ["storage"];
    if (value.includes("middleware")) return ["middleware"];
    if (value.includes("cloud")) return ["cloud"];
    if (value.includes("network")) return ["network"];
    return ["common"];
  };
  const pluginCategory = (plugin: any) => String(plugin?.category || (pluginDomains(plugin).includes("common") ? "shared" : "domain"));
  const filteredPluginRows = pluginRows.filter((plugin: any) => {
    const query = pluginSearch.trim().toLowerCase();
    const wanted = pluginDomainFilter === "virtual_machine" ? "virtual-machine" : pluginDomainFilter;
    const domainMatch = wanted === "all" || pluginDomains(plugin).includes(wanted) || (wanted !== "common" && pluginCategory(plugin) === "shared");
    const searchMatch = !query || `${plugin.id} ${plugin.description} ${list(plugin.provides).join(" ")}`.toLowerCase().includes(query);
    return domainMatch && searchMatch;
  });
  const services = Object.entries(composition.services || harness.service_bindings || {});
  const selectedSessionRow = sessionEvents.data?.session || sessionRows.find((item: any) => item.session_id === selectedSession);
  const traceSpans = list(sessionEvents.data?.trace?.spans).filter((span: any) => {
    const query = traceSearch.trim().toLowerCase();
    return !query || `${span.kind} ${span.name} ${span.plugin_id} ${span.tool} ${span.summary}`.toLowerCase().includes(query);
  });
  const traceExtent = Math.max(1, ...traceSpans.map((span: any) => Number(span.offset_ms || 0) + Number(span.duration_ms || 12)));

  useEffect(() => {
    if (!selectedProfile && (profiles.data?.active_profile || composition.active_profile)) setSelectedProfile(profiles.data?.active_profile || composition.active_profile);
  }, [profiles.data?.active_profile, composition.active_profile, selectedProfile]);
  useEffect(() => {
    if (!selectedSession && sessionRows.length) setSelectedSession(String(sessionRows[0].session_id));
  }, [selectedSession, sessionRows]);
  useEffect(() => {
    if (composerOpen && composerMode === "create") setPluginSource(pluginDraftYaml(pluginDraft));
  }, [composerOpen, composerMode, pluginDraft]);

  const refreshAll = () => { refreshCapabilities(); refreshProfiles(); refreshSessions(); refreshSessionEvents(); };
  async function runAction(task: () => Promise<any>) {
    setAction({ loading: true });
    try { setAction({ loading: false, data: await task() }); refreshAll(); }
    catch (error: any) { setAction({ loading: false, error: error.message }); }
  }
  async function branchSession() {
    if (!selectedSession) return;
    setAction({ loading: true });
    try {
      const data = await apiPost<any>(`/api/harness/sessions/${encodeURIComponent(selectedSession)}/fork`, {});
      setAction({ loading: false, data }); refreshSessions();
      if (data.session_id) setSelectedSession(data.session_id);
    } catch (error: any) { setAction({ loading: false, error: error.message }); }
  }
  function downloadSessionLog() {
    if (!selectedSession || !sessionEvents.data) return;
    const payload = {
      exported_at: new Date().toISOString(),
      session: sessionEvents.data.session,
      integrity: sessionEvents.data.integrity,
      trace: sessionEvents.data.trace,
      events: sessionEvents.data.events,
      disclosure: "Secret-safe audit export; credentials and private model reasoning are excluded.",
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json;charset=utf-8" });
    const href = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = href;
    anchor.download = `opsforge-session-${selectedSession}.json`;
    anchor.click();
    URL.revokeObjectURL(href);
  }
  async function deleteBranch(sessionId = selectedSession) {
    if (!sessionId) return;
    const row = sessionRows.find((item: any) => item.session_id === sessionId) || sessionEvents.data?.session;
    if (!row?.parent_session_id) {
      setAction({ loading: false, error: "Root sessions are audit facts and cannot be deleted; only branch sessions can be deleted." });
      return;
    }
    if (!window.confirm(`Delete branch ${sessionId}? The UI will hide the branch, but audit events are retained.`)) return;
    setAction({ loading: true });
    try {
      const data = await apiDelete<any>(`/api/harness/sessions/${encodeURIComponent(sessionId)}`);
      setAction({ loading: false, data });
      setSelectedSession(String(data.parent_session_id || ""));
      invalidateApiCache("/api/harness/");
      refreshSessions();
      refreshSessionEvents();
    } catch (error: any) { setAction({ loading: false, error: error.message }); }
  }
  function openCreatePlugin(domain: PluginDraft["domain"] = "database", source?: any) {
    const next = source ? draftFromPlugin(source) : { ...PLUGIN_DRAFT_PRESETS[domain] };
    setPluginDraft(next);
    setPluginSource(pluginDraftYaml(next));
    setComposerMode("create");
    setValidation({ loading: false });
    setComposerOpen(true);
  }
  function openImportPlugin() {
    setComposerMode("import");
    setValidation({ loading: false });
    setComposerOpen(true);
  }
  async function validatePlugin() {
    setValidation({ loading: true });
    try { setValidation({ loading: false, data: await apiPost("/api/harness/plugins/validate", { manifest: pluginSource, add_to_active_profile: addToProfile }) }); }
    catch (error: any) { setValidation({ loading: false, error: error.message }); }
  }
  async function downloadPluginProject() {
    setAction({ loading: true });
    try {
      const response = await fetch("/api/harness/plugins/scaffold", {
        method: "POST",
        headers: adminAuthHeaders({ "Content-Type": "application/json", Accept: "application/zip" }),
        body: JSON.stringify({ manifest: pluginSource, add_to_active_profile: false }),
      });
      if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new Error(error.detail || `${response.status} ${response.statusText}`);
      }
      const disposition = response.headers.get("content-disposition") || "";
      const filename = disposition.match(/filename="?([^";]+)"?/i)?.[1] || "opsforge-plugin-project.zip";
      const href = URL.createObjectURL(await response.blob());
      const anchor = document.createElement("a");
      anchor.href = href;
      anchor.download = filename;
      anchor.click();
      URL.revokeObjectURL(href);
      setAction({ loading: false, data: { status: "scaffold_exported", filename } });
    } catch (error: any) { setAction({ loading: false, error: error.message }); }
  }
  async function installPlugin() {
    setAction({ loading: true });
    try {
      const data = await apiPost<any>("/api/harness/plugins/install", { manifest: pluginSource, add_to_active_profile: addToProfile });
      setAction({ loading: false, data });
      setValidation({ loading: false, data: { status: "installed", package: data.package } });
      setComposerOpen(false);
      refreshAll();
    } catch (error: any) { setAction({ loading: false, error: error.message }); }
  }
  async function generatePlugin() {
    if (pluginGoal.trim().length < 12) {
      setPluginGeneration({ loading: false, error: "Describe in at least one full sentence the resources, evidence and recovery criteria the plugin should manage." });
      return;
    }
    setPluginGeneration({ loading: true });
    try {
      const data = await apiPost<any>("/api/harness/plugins/generate", {
        goal: pluginGoal, domain: pluginDraft.domain, include_agent_loop: true, orchestration_mode: "plan-execute",
      });
      setPluginGeneration({ loading: false, data });
      setPluginSource(data.manifest);
      setComposerMode("import");
      setValidation({ loading: false, data: { status: "generated", package: data.package } });
    } catch (error: any) { setPluginGeneration({ loading: false, error: error.message }); }
  }

  return <div className="capability-stack harness-console">
    <div className="surface harness-surface">
      <SectionHead icon={BrainCircuit} title="OpsForge Plugin Center" meta={`${harness.summary?.active || 0}/${pluginRows.length || 0} plugins active`} action={<div className="harness-head-actions"><button className="primary" onClick={() => openCreatePlugin()}><Plus size={14} />New plugin</button><button className="ghost" onClick={openImportPlugin}><Upload size={14} />Import YAML</button><button className="ghost" onClick={refreshAll}><RefreshCcw size={14} />Refresh runtime</button></div>} />
      <div className="harness-runtime-strip">
        <div><span>Runtime</span><strong>{String(harness.runtime || "OpsForgePluginHarness/v1")}</strong></div>
        <div><span>Active profile</span><strong>{composition.active_profile || "production"}</strong></div>
        <div><span>Durable sessions</span><strong>{harness.event_store?.sessions || 0} · {harness.event_store?.events || 0} events</strong></div>
        <div><span>Scale profile</span><strong>{harness.scalability?.distributed_ready ? "Distributed ready" : "Single replica"}</strong></div>
        <div><span>Safety boundary</span><strong>Typed action · Approval · Readback</strong></div>
      </div>
      <div className="harness-view-tabs">
        <button className={view === "runtime" ? "active" : ""} onClick={() => setView("runtime")}><Layers3 size={14} />Plugins and Profile</button>
        <button className={view === "services" ? "active" : ""} onClick={() => setView("services")}><Workflow size={14} />Service dependency graph</button>
        <button className={view === "author" ? "active" : ""} onClick={() => setView("author")}><TerminalSquare size={14} />Team onboarding</button>
        <button className={view === "sessions" ? "active" : ""} onClick={() => setView("sessions")}><GitBranch size={14} />Events and branches</button>
        <button className={view === "security" ? "active" : ""} onClick={() => setView("security")}><ShieldCheck size={14} />Permissions and audit</button>
      </div>
      {action.error && <div className="inline-error">{action.error}</div>}
      {action.data && <div className="harness-action-ok"><CheckCircle2 size={14} />Runtime operations have been written to the audit event stream</div>}

      {composerOpen && <div className="harness-composer">
        <header><div><span>PLUGIN WORKBENCH</span><strong>{composerMode === "create" ? "Create in the frontend SRE Plugin" : "Import existing plugin Manifest"}</strong><small>{composerMode === "create" ? "Fill in services, trigger events and scope; the page generates a validatable Manifest. " : "For existing team repositories or remote Provider; Plaintext credentials will be rejected."}</small></div><button className="ghost tiny" onClick={() => setComposerOpen(false)}><X size={13} />Close</button></header>
        <div className="harness-composer-mode"><button className={composerMode === "create" ? "active" : ""} onClick={() => { setComposerMode("create"); setPluginSource(pluginDraftYaml(pluginDraft)); }}><Plus size={13} />Create visually</button><button className={composerMode === "import" ? "active" : ""} onClick={() => setComposerMode("import")}><TerminalSquare size={13} />YAML / Advanced mode</button></div>
        <div className="harness-ai-author"><span><BrainCircuit size={16} /></span><div><strong>Let the model design a plugin for me</strong><small>Describe the resource interfaces, evidence to collect, actions it may propose and recovery criteria; the model-generated Manifest still requires contract validation and manual installation.</small><textarea value={pluginGoal} onChange={(event) => setPluginGoal(event.target.value)} placeholder="For example: connect a database group to MySQL, Provides instance inventory, slow query and replication lag evidence; may propose parameter tuning and failover plans; recovery is judged by replication recovery, falling error rate and business probes passing." /></div><button className="primary" onClick={generatePlugin} disabled={pluginGeneration.loading}>{pluginGeneration.loading ? <Loader2 className="spin" size={14} /> : <BrainCircuit size={14} />}AI Generate</button></div>
        {pluginGeneration.error && <div className="inline-error">{pluginGeneration.error}</div>}
        {pluginGeneration.data?.explanation && <div className="harness-action-ok"><CheckCircle2 size={14} />{pluginGeneration.data.explanation}</div>}
        <div className="harness-template-switch"><span>Plugin category templates</span><button onClick={() => openCreatePlugin("common")}><Layers3 size={13} />Shared</button><button onClick={() => openCreatePlugin("kubernetes")}><Boxes size={13} />K8s</button><button onClick={() => openCreatePlugin("database")}><Database size={13} />Database</button><button onClick={() => openCreatePlugin("virtual_machine")}><ServerCog size={13} />VM / Host</button><button onClick={() => openCreatePlugin("storage")}><HardDrive size={13} />Storage</button><button onClick={() => openCreatePlugin("middleware")}><Workflow size={13} />Middleware</button><button onClick={() => openCreatePlugin("cloud")}><CloudCog size={13} />Cloud resources</button><button onClick={() => openCreatePlugin("network")}><Network size={13} />Network</button></div>
        {composerMode === "create" && <div className="harness-draft-grid">
          <label>Plugin ID<input value={pluginDraft.id} onChange={(event) => setPluginDraft({ ...pluginDraft, id: event.target.value.toLowerCase() })} placeholder="team.database-provider" /><small>Globally unique; only lowercase letters, digits, dots and hyphens.</small></label>
          <label>Version<input value={pluginDraft.version} onChange={(event) => setPluginDraft({ ...pluginDraft, version: event.target.value })} placeholder="1.0.0" /><small>Use SemVer, bump the major version when upgrading interfaces.</small></label>
          <label>Display name<input value={pluginDraft.title} onChange={(event) => setPluginDraft({ ...pluginDraft, title: event.target.value })} /></label>
          <label>Scope<input value={pluginDraft.scope} onChange={(event) => setPluginDraft({ ...pluginDraft, scope: event.target.value })} placeholder="global / cluster:x / job:x" /><small>At call time, first match the nearest scope, then compare priority. </small></label>
          <label className="wide">Plugin description<input value={pluginDraft.description} onChange={(event) => setPluginDraft({ ...pluginDraft, description: event.target.value })} /></label>
          <label>Which services does it provide<textarea value={pluginDraft.provides} onChange={(event) => setPluginDraft({ ...pluginDraft, provides: event.target.value })} /><small>One per line; when the runtime requests these services, this plugin becomes a candidate.</small></label>
          <label>Which services it depends on<textarea value={pluginDraft.requires} onChange={(event) => setPluginDraft({ ...pluginDraft, requires: event.target.value })} /><small>When dependencies are unmet, keep pending, Will not start in a degraded state.</small></label>
          <label>Subscribe to events<input value={pluginDraft.eventName} onChange={(event) => setPluginDraft({ ...pluginDraft, eventName: event.target.value })} placeholder="inventory/discovered" /><small>Invoked in observe mode when this event is published.</small></label>
          <label>Priority<input type="number" value={pluginDraft.priority} onChange={(event) => setPluginDraft({ ...pluginDraft, priority: Number(event.target.value) })} /><small>Same scope type of Provider, higher value wins.</small></label>
          <div className="harness-call-preview"><strong>When will this plugin be invoked?</strong><p>① Request <code>{pluginDraft.provides.split(/[\n,]/).filter(Boolean)[0] || "your declared service"}</code>; ② scope matches <code>{pluginDraft.scope || "global"}</code>; ③ dependencies are met; or upon receiving <code>{pluginDraft.eventName || "Subscribe to events"}</code>. </p><small><ShieldCheck size={12} />This wizard only generates declarative plugins: they can read evidence and propose, but never write production resources directly.</small></div>
        </div>}
        <div className="harness-manifest-editor"><div><strong>{composerMode === "create" ? "Live-generated Manifest" : "Plugin Manifest"}</strong><small>{composerMode === "create" ? "When hand-writing a remote Provider , switch to YAML / Advanced mode." : "Supports declarative plugins and isolated remote read-only Provider. "}</small></div><textarea value={pluginSource} readOnly={composerMode === "create"} onChange={(event) => { setPluginSource(event.target.value); setValidation({ loading: false }); }} spellCheck={false} aria-label="Plugin YAML" /></div>
        <footer><label><input type="checkbox" checked={addToProfile} onChange={(event) => setAddToProfile(event.target.checked)} />Add to current Profile and hot-reload</label><span>{profiles.data?.package_write_enabled ? "Runtime writes enabled" : "Production writes locked: set HARNESS_PACKAGE_RUNTIME_WRITE_ENABLED=true"}</span><button className="ghost" disabled={validation.loading} onClick={validatePlugin}>{validation.loading ? <Loader2 className="spin" size={14} /> : <ShieldCheck size={14} />}Validate</button><button className="ghost" disabled={action.loading} onClick={downloadPluginProject}><Download size={14} />Download full plugin project</button><button className="primary" disabled={action.loading || !profiles.data?.package_write_enabled} onClick={installPlugin}>{action.loading ? <Loader2 className="spin" size={14} /> : <Upload size={14} />}Install and reload</button></footer>
        {validation.error && <div className="inline-error">{validation.error}</div>}
        {validation.data && <div className="harness-action-ok"><CheckCircle2 size={14} />{validation.data.package?.id} · {validation.data.package?.version} · Contract validation passed</div>}
      </div>}

      {view === "runtime" && <div className="harness-runtime-grid">
        <div className="harness-agent-catalog"><div className="harness-agent-catalog-head"><div><small>DOMAIN AGENTS</small><h3>Resource domain Agent Combinations</h3><p>Each Agent reuses shared plugins and loads only this domain's plugins and Skills. </p></div><code>Agent = shared plugins + domain plugins + skills</code></div><div>{list(harness.agents).map((agent: any) => <button key={agent.id} className={agent.status === "active" ? "active" : "pending"} onClick={() => { const domain = String(agent.domain || "common").replace("-", "_") as PluginDomain; setPluginDomainFilter(domain); }}><span><Bot size={16} /><strong>{PLUGIN_DOMAIN_LABELS[String(agent.domain || "common").replace("-", "_") as PluginDomain] || agent.domain}</strong></span><small>{list(agent.shared_plugins).length} Shared · {list(agent.domain_plugins).length} dedicated</small><StatusPill status={agent.status || "pending"} /></button>)}</div></div>
        <div className="harness-profile-panel"><small>PROFILE / BUNDLE / PATCH</small><h3>Combined runtime environment</h3><p>Per environment, wholesale replace the models, evidence,Skill or resource Provider; Plugin updates require no control-plane core code changes.</p><label>Profile<select value={selectedProfile} onChange={(event) => setSelectedProfile(event.target.value)}>{profileRows.map((item: any) => <option key={item.id} value={item.id}>{item.id}{item.active ? " · active" : ""}</option>)}</select></label><div><button className="primary" disabled={action.loading || !profiles.data?.runtime_write_enabled} onClick={() => runAction(() => apiPost("/api/harness/profiles/activate", { profile: selectedProfile }))}>Apply Profile</button><button className="ghost" disabled={action.loading} onClick={() => runAction(() => apiPost("/api/harness/plugins/reload", {}))}>Hot-reload plugins</button></div>{!profiles.data?.runtime_write_enabled && <small className="harness-lock-note">Locked by default in production; set HARNESS_PROFILE_RUNTIME_WRITE_ENABLED=true and operators can enable it.</small>}</div>
        <div className="harness-plugin-browser"><div className="harness-plugin-filters"><div>{(["all", ...Object.keys(PLUGIN_DOMAIN_LABELS)] as const).map((domain) => <button key={domain} className={pluginDomainFilter === domain ? "active" : ""} onClick={() => setPluginDomainFilter(domain as any)}>{domain === "all" ? "All" : PLUGIN_DOMAIN_LABELS[domain as PluginDomain]}</button>)}</div><label><Search size={13} /><input value={pluginSearch} onChange={(event) => setPluginSearch(event.target.value)} placeholder="Search plugins / Services" /></label></div><div className="harness-plugin-list rich">{filteredPluginRows.map((plugin: any) => <button type="button" key={plugin.id} className={plugin.status === "active" ? "active" : "pending"} onClick={() => setSelectedPluginId(plugin.id)}><i /><span><strong>{plugin.id}<em>{plugin.version}</em></strong><small>{plugin.description}</small><div className="harness-plugin-class"><b>{pluginCategory(plugin) === "shared" ? "Shared" : pluginCategory(plugin) === "domain-agent" ? "Domain Agent" : "Domain-specific"}</b>{pluginDomains(plugin).map((domain) => <code key={domain}>{domain}</code>)}</div><code>{list(plugin.provides).join(" · ") || list(plugin.events).join(" · ") || "lifecycle-only"}</code><u>View invocation conditions and safety boundary <ChevronRight size={11} /></u></span><b>{plugin.status}</b></button>)}</div></div>
        {externalPackages.some((item: any) => item.ui?.title) && <div className="harness-ui-contributions"><small>PLUGIN UI CONTRIBUTIONS</small>{externalPackages.filter((item: any) => item.ui?.title).map((item: any) => <article key={item.id}><span><Layers3 size={14} /></span><div><strong>{item.ui.title}</strong><small>{item.ui.group || "extension"} · {item.id}</small><p>{item.description || list(item.provides).join(" · ")}</p></div><StatusPill status={item.package_status || "discovered"} /></article>)}</div>}
      </div>}

      {selectedPluginId && <div className="harness-detail-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) setSelectedPluginId(""); }}><aside className="harness-plugin-detail">
        <header><div><span>PLUGIN DETAIL</span><strong>{pluginDetail.data?.plugin?.ui?.title || pluginDetail.data?.plugin?.id || selectedPluginId}</strong><small>{pluginDetail.data?.plugin?.description || "Reading plugin contracts, invocation conditions and safety boundary"}</small></div><button className="ghost tiny" onClick={() => setSelectedPluginId("")}><X size={13} />Close</button></header>
        {pluginDetail.loading && <Empty text="Resolving plugin services, events and permissions" />}
        {pluginDetail.error && <div className="inline-error">{pluginDetail.error}<button className="ghost tiny" onClick={refreshPluginDetail}><RefreshCcw size={12} />Retry</button></div>}
        {pluginDetail.data && <>
          <div className="harness-detail-summary"><div><span>Status</span><StatusPill status={pluginDetail.data.plugin.status || pluginDetail.data.plugin.package_status || "discovered"} /></div><div><span>Version / Source</span><strong>{pluginDetail.data.plugin.version} · {pluginDetail.data.plugin.source || pluginDetail.data.security.runtime_type}</strong></div><div><span>Category / Resource domain</span><strong>{pluginDetail.data.classification.shared ? "Shared plugins" : pluginDetail.data.classification.category === "domain-agent" ? "Resource domain Agent" : "Domain-specific plugin"} · {list(pluginDetail.data.classification.domains).join(" / ")}</strong></div><div><span>Available for Agent Use</span><strong>{list(pluginDetail.data.classification.agents).join(" / ")}</strong></div><div><span>Scope / Priority</span><strong>{pluginDetail.data.invocation.scope} · p{pluginDetail.data.invocation.priority}</strong></div><div><span>Recent call records</span><strong>{pluginDetail.data.recent_invocation_count}</strong></div></div>
          <section><h4><Workflow size={15} />Under what circumstances will it be invoked?</h4><ol>{list(pluginDetail.data.invocation.conditions).map((item: any, index: number) => <li key={`${item}-${index}`}>{item}</li>)}</ol><div className="harness-contract-columns"><div><b>Provides</b>{list(pluginDetail.data.invocation.provides).length ? list(pluginDetail.data.invocation.provides).map((item: any) => <code key={item}>{item}</code>) : <small>No services provided</small>}</div><div><b>Requires</b>{list(pluginDetail.data.invocation.requires).length ? list(pluginDetail.data.invocation.requires).map((item: any) => <code key={item}>{item}</code>) : <small>No prerequisites</small>}</div><div><b>Events</b>{list(pluginDetail.data.invocation.events).length ? list(pluginDetail.data.invocation.events).map((item: any) => <code key={item.name}>{item.name} · {item.mode}</code>) : <small>No event subscriptions</small>}</div></div></section>
          <section><h4><ShieldCheck size={15} />Safety boundary</h4><ul>{list(pluginDetail.data.security.boundaries).map((item: any) => <li key={item}>{item}</li>)}</ul><div className="harness-permission-groups"><div><b>Granted</b>{list(pluginDetail.data.security.granted_permissions).length ? list(pluginDetail.data.security.granted_permissions).map((item: any) => <code key={item}>{item}</code>) : <small>Built-in capabilities execute under core policy</small>}</div><div><b>Denied</b>{list(pluginDetail.data.security.denied_permissions).length ? list(pluginDetail.data.security.denied_permissions).map((item: any) => <code className="denied" key={item}>{item}</code>) : <small>No denied permissions right now</small>}</div></div></section>
          <section><h4><FileClock size={15} />Recent calls and audit</h4>{list(pluginDetail.data.recent_invocations).length ? <div className="harness-plugin-events">{list(pluginDetail.data.recent_invocations).map((event: any) => <div key={event.event_id}><strong>{event.type}</strong><small>{timeText(event.timestamp)} · {event.session_id}</small><p>{event.message || event.status}</p></div>)}</div> : <Empty text="No call events for plugin_id yet; they appear here once the service is actually invoked" />}</section>
          <footer><button className="ghost" onClick={() => { setView("author"); setSelectedPluginId(""); }}><Eye size={13} />View developer notes</button><button className="primary" onClick={() => { openCreatePlugin("database", pluginDetail.data.plugin); setSelectedPluginId(""); }}><Plus size={13} />Create new from this template</button></footer>
        </>}
      </aside></div>}

      {view === "services" && <div className="harness-service-map"><div className="harness-map-legend"><span><i className="provider" />Provider</span><span><i className="consumer" />Consumer dependency</span><b>{services.length} service seams</b></div>{services.length ? services.map(([service, providers]: [string, any]) => { const consumers = pluginRows.filter((plugin: any) => list(plugin.requires).includes(service)); return <div className="harness-service-row" key={service}><div className="harness-service-node"><Network size={14} /><strong>{service}</strong></div><div className="harness-provider-stack">{list(providers).map((provider: any) => <span key={`${provider.plugin_id}-${provider.scope}`} className={provider.active === false ? "muted" : ""}>{provider.plugin_id}<small>{provider.scope || "global"} · p{provider.priority || 0}</small></span>)}</div><ChevronRight size={14} /><div className="harness-consumer-stack">{consumers.length ? consumers.map((consumer: any) => <span key={consumer.id}>{consumer.id}</span>) : <small>No downstream dependencies</small>}</div></div>; }) : <Empty text="No service bindings to display" />}</div>}

      {view === "author" && <div className="harness-author-grid">
        <section className="harness-author-start"><div><span>START HERE</span><strong>No core code changes needed: start from a domain template</strong><p>First declare the plugin's provided services, dependencies, trigger events and permissions in the frontend, then implement the actual database/VM/access as isolated Provider; finally use Skill to describe evidence collection, changes, rollback and recovery criteria.</p></div><button className="primary" onClick={() => openCreatePlugin()}><Plus size={14} />Create your first plugin</button></section>
        <article><span>01</span><Database size={21} /><strong>Resources and evidence Provider</strong><p>database group or VM group only implements this domain's inventory, evidence, health and verify services and does not depend on SRE the core implementation.</p><code>provides: inventory.database</code><code>requires: session.events</code></article>
        <article><span>02</span><BrainCircuit size={21} /><strong>Skill and Action Proposals</strong><p>Write diagnostic steps, candidate root causes, minimal changes, rollback and recovery criteria as Skill; Plugins can only propose; they cannot bypass approval and execute directly.</p><code>permission: ops:propose</code><code>action: typed contract</code></article>
        <article><span>03</span><ShieldCheck size={21} /><strong>Enterprise execution adapter</strong><p>Real write operations are handed to isolated Provider, DBA/virtualization executors or enterprise script platforms;OpsForge with unified approval, audit and read-after-write.</p><code>approval → execute → readback</code><code>plaintext secrets: denied</code></article>
        <article><span>04</span><CheckCircle2 size={21} /><strong>Acceptance and quantifiable outcomes</strong><p>Provides idempotent probes, timeouts, error codes and business recovery criteria; an issue counts as solved by the plugin only after the real resource has recovered.</p><code>ready + stable + symptom absent</code><code>record: plugin / skill / outcome</code></article>
        <section><strong>Minimal delivery set for teams</strong><div><b>1</b><span>Plugin manifest: ID, SemVer, provides/requires, scope, permissions</span></div><div><b>2</b><span>Read-only Provider: resource inventory, evidence collection, health checks, recovery verification</span></div><div><b>3</b><span>Skill package: trigger signals, evidence collection, root cause, change proposals, rollback, verification contracts</span></div><div><b>4</b><span>Execution contract: typed parameters, idempotency keys, approval risk, read-back results; credentials use only Secret references</span></div><div><b>5</b><span>Contract tests: missing dependencies fail-closed, permission denial, timeout, rollback and recovery closed loop</span></div></section>
      </div>}

      {view === "sessions" && <div className="harness-session-grid">
        <aside>{sessionRows.map((session: any) => <button key={session.session_id} className={selectedSession === session.session_id ? "active" : ""} onClick={() => setSelectedSession(session.session_id)}><span><strong>{session.session_id}</strong><small>{session.parent_session_id ? "branch" : "root"} · {session.phase || "runtime"} · {session.event_count} events</small></span><StatusPill status={session.status || "recorded"} /></button>)}</aside>
        <section>
          <div className="harness-session-toolbar"><div><strong>{selectedSession || "Select a session"}</strong><small>{sessionEvents.data?.integrity?.valid === false ? "Hash chain verification failed" : `Append-only hash chain verified · ${list(sessionEvents.data?.children).length} child sessions`}</small></div><button className="ghost" disabled={!selectedSession || action.loading} onClick={branchSession}><GitBranch size={13} />Branch from current position</button>{selectedSessionRow?.parent_session_id && <button className="danger-outline" disabled={action.loading || /running|executing|in_progress/i.test(String(selectedSessionRow.status || ""))} onClick={() => deleteBranch()}><Trash2 size={13} />Delete branch</button>}<button className="primary" disabled={!selectedSession || action.loading} onClick={() => runAction(() => apiPost(`/api/harness/sessions/${encodeURIComponent(selectedSession)}/resume`, {}))}><Workflow size={13} />Resume session</button></div>
          {selectedSessionRow?.parent_session_id && <div className="harness-branch-notice"><GitBranch size={13} /><span>This is from <button onClick={() => setSelectedSession(selectedSessionRow.parent_session_id)}>{selectedSessionRow.parent_session_id}</button> branches created from it. Deletion uses audit tombstones: hidden in the UI, but event evidence is never physically erased.</span></div>}
          {list(sessionEvents.data?.children).length > 0 && <div className="harness-child-sessions">{list(sessionEvents.data?.children).map((child: any) => <div key={child.session_id}><button onClick={() => setSelectedSession(child.session_id)}><GitBranch size={11} />{child.session_id}<small>{child.status}</small></button><button className="delete" title="Delete this branch" disabled={/running|executing|in_progress/i.test(String(child.status || ""))} onClick={() => deleteBranch(child.session_id)}><Trash2 size={11} /></button></div>)}</div>}
          <div className="harness-session-modebar"><div><button className={sessionMode === "events" ? "active" : ""} onClick={() => setSessionMode("events")}><MessageSquareText size={13} />Session</button><button className={sessionMode === "trace" ? "active" : ""} onClick={() => setSessionMode("trace")}><Activity size={13} />Trace</button></div><button className="ghost" disabled={!selectedSession} onClick={downloadSessionLog}>Session log <Download size={13} /></button></div>
          {sessionMode === "trace" && sessionEvents.data?.trace && <div className="harness-agent-trace studio">
            <header><div><span>AGENT TRACE</span><strong>Input · Model · Agent · Tools</strong></div><small>Structured decision summary with real tool receipts</small></header>
            <div className="harness-trace-console"><div className="harness-trace-kpis"><span><FileClock size={12} />Duration <b>{Number(sessionEvents.data.trace.summary?.duration_ms || 0) >= 1000 ? `${(Number(sessionEvents.data.trace.summary.duration_ms) / 1000).toFixed(1)}s` : `${sessionEvents.data.trace.summary?.duration_ms || 0}ms`}</b></span><span><MessageSquareText size={12} />Turns <b>{sessionEvents.data.trace.summary?.turns || 0}</b></span><span><TerminalSquare size={12} />Calls <b>{sessionEvents.data.trace.summary?.calls || 0}</b></span><label><Search size={13} /><input value={traceSearch} onChange={(event) => setTraceSearch(event.target.value)} placeholder="Search Span / Skill / Plugin / Tool" /></label></div>
              <div className="harness-trace-waterfall">{["Input", "Model", "Agent", "Tools"].map((lane) => <div className={`lane ${lane.toLowerCase()}`} key={lane}><b>{lane}</b><span>{traceSpans.filter((span: any) => span.lane === lane).map((span: any) => <button key={span.span_id} title={`${span.kind}: ${span.name} · ${span.duration_ms || 0}ms`} style={{ left: `${Math.min(98, (Number(span.offset_ms || 0) / traceExtent) * 100)}%`, width: `${Math.max(1.6, Math.min(100, (Number(span.duration_ms || 12) / traceExtent) * 100))}%` }} />)}</span></div>)}</div>
            </div>
            <div className="harness-trace-summary">{Object.entries(sessionEvents.data.trace.summary?.plugins || {}).slice(0, 10).map(([plugin, count]) => <code key={plugin}>{plugin} <b>{String(count)}</b></code>)}</div>
            <div className="harness-trace-spans">{traceSpans.map((span: any) => <article key={span.span_id}><i className={span.kind} /><div><strong><em>{String(span.kind).toUpperCase()}</em>{span.name}</strong><small>#{span.seq} · {span.plugin_id}{span.tool ? ` · ${span.tool}` : ""}{span.model_profile_id ? ` · model:${span.model_profile_id}` : ""} · {span.duration_ms || 0}ms</small><p>{span.summary || span.status}</p></div><StatusPill status={span.status || "recorded"} /></article>)}</div>
            <footer><ShieldCheck size={12} />Shows context summary,Skill, plugins, tools, approvals, changes and verification; keys, raw Prompt and the model's private chain of thought are never exposed.</footer>
          </div>}
          {sessionMode === "events" && <div className="harness-event-timeline">{list(sessionEvents.data?.events).map((event: any) => <div key={event.event_id}><i /><span><strong>{event.type}</strong><small>#{event.seq} · {event.plugin_id || event.tool || event.stage || "runtime"} · {timeText(event.timestamp)}</small><p>{event.message || event.status}</p>{list(event.data?.artifact_paths).length > 0 && <footer>{list(event.data.artifact_paths).map((path: any) => <code key={path}>{path}</code>)}</footer>}</span><StatusPill status={event.status || "recorded"} /></div>)}</div>}
        </section>
      </div>}

      {view === "security" && <div className="harness-security-grid"><div><ShieldCheck size={22} /><strong>External code never enters the API process</strong><p>Third-party plugins may only use declarative or isolated remote Provider; Unsigned plugins cannot request files, subprocesses, credentials or K8s write permissions.</p></div><div><GitBranch size={22} /><strong>Operations are traceable and branchable</strong><p>Session events are append-only and hash-chained, supporting replay, fork, resume and child session drill-down.</p></div><div><CheckCircle2 size={22} /><strong>Monotonic safety gates</strong><p>No plugin can bypass typed action, risk policy, item-by-item human approval, read-back on the same target and recovery verification.</p></div><div className="harness-permission-table"><strong>Allowed external permissions</strong>{list(composition.security?.safe_external_permissions).map((item: any) => <code key={item}>{item}</code>)}<strong>Always reserved by the core</strong>{["kubernetes:mutate", "ops:execute", "secrets:read"].map((item) => <code className="denied" key={item}>{item}</code>)}</div></div>}
    </div>
    <div className="surface"><SectionHead icon={TerminalSquare} title="Controlled ops capabilities" meta={capabilities?.planner} /><div className="capability-grid">{list(capabilities?.actions).map((item: any) => <div className="capability-card" key={item.action || item.id}><span>{item.risk || "controlled"}</span><strong>{item.action || item.id || item.name}</strong><p>{item.description || item.summary || "evidence, dry run, approval, execution, read-after-write and recovery verification"}</p></div>)}</div></div>
  </div>;
}

export function PluginCenterPage() {
  const [capabilities, refreshCapabilities] = useAsync<any>(() => apiGet("/api/ops/capabilities"), []);
  return <div className="unified-page plugin-center-page">
    {capabilities.error && <div className="inline-error">{capabilities.error}</div>}
    {capabilities.loading && !capabilities.data ? <div className="surface"><Empty text="Loading the plugin runtime and service dependency graph" /></div> : <HarnessConsole capabilities={capabilities.data} refreshCapabilities={refreshCapabilities} />}
  </div>;
}

export function OperationsPage() {
  const [tab, setTab] = useState<"scan" | "incidents" | "alerts" | "postmortems" | "capabilities">("scan");
  const [cluster, setCluster] = useState("all");
  const [namespace, setNamespace] = useState("all");
  const [intent, setIntent] = useState("crashloop");
  const [severity, setSeverity] = useState("auto");
  const [scan, setScan] = useState<ApiState<any>>({ loading: false });
  const [inventory] = useAsync<any>(() => apiGet("/api/rancher/inventory").catch(() => ({ clusters: [], inventory: [] })), []);
  const [incidents, refreshIncidents] = useAsync<any>(() => apiGet("/api/incidents"), []);
  const [alerts, refreshAlerts] = useAsync<any>(() => apiGet("/api/alerts"), []);
  const [postmortems, refreshPostmortems] = useAsync<any>(() => apiGet("/api/postmortems"), []);
  const [capabilities, refreshCapabilities] = useAsync<any>(() => apiGet("/api/ops/capabilities"), []);
  const sources = { incidents: list(incidents.data?.incidents), alerts: list(alerts.data?.alerts), postmortems: list(postmortems.data?.postmortems) };
  const rows = tab === "scan" || tab === "capabilities" ? [] : sources[tab];
  const clusters = list(inventory.data?.clusters);
  const scoped = cluster === "all" ? list(inventory.data?.inventory) : list(inventory.data?.inventory).filter((item: any) => cluster === item.cluster?.id || cluster === item.cluster?.name);
  const namespaces = Array.from(new Set(scoped.flatMap((item: any) => list(item.namespaces).map((entry: any) => String(entry.name))))).sort();
  const refresh = () => { refreshIncidents(); refreshAlerts(); refreshPostmortems(); refreshCapabilities(); };
  async function runScan() {
    setScan({ loading: true });
    try { setScan({ loading: false, data: await apiPost("/api/alert/scan", { cluster, namespace, intent, severity, auto_healing_enabled: false }) }); }
    catch (error: any) { setScan({ loading: false, error: error.message }); }
  }
  return <div className="unified-page">
    <div className="page-commandbar"><div className="segmented"><button className={tab === "scan" ? "active" : ""} onClick={() => setTab("scan")}>Diagnostic scan</button><button className={tab === "incidents" ? "active" : ""} onClick={() => setTab("incidents")}>Events</button><button className={tab === "alerts" ? "active" : ""} onClick={() => setTab("alerts")}>Alerts</button><button className={tab === "postmortems" ? "active" : ""} onClick={() => setTab("postmortems")}>Review</button><button className={tab === "capabilities" ? "active" : ""} onClick={() => setTab("capabilities")}>Ops tools</button></div><button className="ghost" onClick={refresh}><RefreshCcw size={15} />Refresh</button></div>
    {tab === "capabilities" && <HarnessConsole capabilities={capabilities.data} refreshCapabilities={refreshCapabilities} />}
    {tab === "scan" ? <div className="operations-scan-grid"><div className="surface"><SectionHead icon={Search} title="Evidence scan" meta="Only triggered after real signals are found AI Diagnosis" /><div className="ops-scan-form"><label>Cluster<select value={cluster} onChange={(event) => { setCluster(event.target.value); setNamespace("all"); }}><option value="all">All clusters</option>{clusters.map((item: any) => <option key={item.id} value={item.id}>{item.name || item.id}</option>)}</select></label><label>Namespace<select value={namespace} onChange={(event) => setNamespace(event.target.value)}><option value="all">All Namespace</option>{namespaces.map((item) => <option key={item} value={item}>{item}</option>)}</select></label><label>Anomaly type<select value={intent} onChange={(event) => setIntent(event.target.value)}><option value="crashloop">CrashLoop / Image / OOM</option><option value="pending">Pending / Scheduling</option><option value="highcpu">High CPU</option></select></label><label>Severity<select value={severity} onChange={(event) => setSeverity(event.target.value)}><option value="auto">Auto-detect</option><option value="P1">P1</option><option value="P2">P2</option><option value="P3">P3</option></select></label><button className="primary" onClick={runScan} disabled={scan.loading}>{scan.loading ? <Loader2 className="spin" size={15} /> : <Search size={15} />}Scan and diagnose</button></div></div><div className="surface"><SectionHead icon={BrainCircuit} title="Diagnosis result" meta={scan.data?.status || "waiting"} />{scan.error && <div className="inline-error">{scan.error}</div>}{scan.data ? <div className="scan-result"><StatusPill status={scan.data.status || "ok"} /><h3>{scan.data.reason || scan.data.scan?.findings?.[0]?.issue?.reason || "Scan complete"}</h3><p>{scan.data.results?.[0]?.answer || scan.data.answer || `Checked ${scan.data.evidence?.pods_checked ?? list(scan.data.scan?.findings).length} Pod, found ${list(scan.data.scan?.findings).length} matching signals.`}</p><div className="compact-list">{list(scan.data.scan?.findings).map((item: any) => <div className="compact-row" key={`${item.cluster}-${item.namespace}-${item.name}`}><span className="resource-icon risk"><Boxes size={14} /></span><div><strong>{item.name}</strong><small>{item.cluster}/{item.namespace} · {item.issue?.reason || item.phase}</small></div><StatusPill status={scan.data.scan?.severity || "warning"} /></div>)}</div></div> : <Empty text="Select the scope and anomaly type to start scanning" />}</div></div> : tab === "capabilities" ? <div className="capability-stack"><div className="surface harness-surface"><SectionHead icon={BrainCircuit} title="DeepSeek Harness Kernel" meta={`${capabilities.data?.harness?.summary?.active || 0}/${capabilities.data?.harness?.summary?.total || 0} plugins active`} /><div className="harness-runtime-strip"><div><span>Runtime</span><strong>{String(capabilities.data?.harness?.runtime || "OpsForgePluginHarness/v1")}</strong></div><div><span>Architecture</span><strong>Everything is a Plugin</strong></div><div><span>Event patterns</span><strong>Waterfall · Serial · Parallel</strong></div><div><span>Production boundary</span><strong>Execute after approval · read-after-write</strong></div></div><div className="harness-plugin-list">{list(capabilities.data?.harness?.plugins).map((plugin: any) => <div key={plugin.id} className={plugin.status === "active" ? "active" : "pending"}><i /><span><strong>{plugin.id}</strong><small>{plugin.description}</small></span><b>{plugin.status}</b></div>)}</div></div><div className="surface"><SectionHead icon={TerminalSquare} title="Controlled ops capabilities" meta={capabilities.data?.planner} /><div className="capability-grid">{list(capabilities.data?.actions).map((item: any) => <div className="capability-card" key={item.action || item.id}><span>{item.risk || "controlled"}</span><strong>{item.action || item.id || item.name}</strong><p>{item.description || item.summary || "Executes with evidence, dry run, approval and recovery verification"}</p></div>)}</div></div></div> : <div className="surface"><SectionHead icon={tab === "incidents" ? BellRing : tab === "alerts" ? AlertTriangle : FileClock} title={tab === "incidents" ? "Event timeline" : tab === "alerts" ? "Alert records" : "Review report"} meta={`${rows.length} records`} />{rows.length ? <div className="timeline-list">{rows.slice().reverse().map((item: any, index: number) => <div className="timeline-item" key={item.incident_id || item.id || index}><i /><div><div><strong>{item.title || item.alert_name || item.name || "Record"}</strong><StatusPill status={item.status || item.severity || "recorded"} /></div><p>{item.summary || item.description || item.root_cause || item.report || "Entered the audit timeline"}</p><small>{item.cluster || ""} {item.namespace || ""} · {timeText(item.created_at || item.timestamp)}</small></div></div>)}</div> : <Empty text="No records yet; new alerts and handling appear here automatically" />}</div>}
  </div>;
}

type SkillChoice = {
  id: string;
  label?: string;
  name?: string;
  description?: string;
  when_to_use?: string;
  operator_note?: string;
  rollback?: string;
  risk?: string;
  auto_allowed?: boolean;
  allowed_targets?: string[];
  required_evidence?: string[];
};

const fallbackSkillOptions = {
  applies_to: [
    { id: "Pod", label: "Pod", description: "A single running instance, for log, restart, mount, probe and scheduling issues." },
    { id: "Deployment", label: "Deployment", description: "Stateless workloads, for template, image, replica and release issues." },
    { id: "StatefulSet", label: "StatefulSet", description: "Stateful workloads; watch stable identity and persistent volumes." },
    { id: "Service", label: "Service", description: "Service discovery and traffic entry, for selector, ports and Endpoint issues." },
    { id: "Node", label: "Node", description: "Cluster nodes, for pressure,NotReady, isolation and rescheduling issues." },
    { id: "PVC", label: "PVC", description: "Storage claim, for Pending, expansion and binding issues." },
    { id: "Database", label: "Database", description: "database instances or clusters, for connection, slow SQL, locks, replication, capacity and backup issues." },
    { id: "MySQL", label: "MySQL", description: "MySQL / MariaDB instances, focusing on connection pools, replication, slow queries and InnoDB locks." },
    { id: "Oracle", label: "Oracle", description: "Oracle database instances, focusing on tablespaces, sessions, archiving, lock waits and Data Guard. " },
    { id: "Redis", label: "Redis", description: "Cache and in-memory databases; watch memory, replication, slow commands, expiry policy and connection count." },
    { id: "VirtualMachine", label: "VirtualMachine", description: "VMs, cloud hosts or physical hosts, for system services, disk, network and Agent issues." },
    { id: "LinuxHost", label: "LinuxHost", description: "Linux hosts, suited for systemd, filesystem, kernel, process and network troubleshooting." },
    { id: "StorageArray", label: "StorageArray", description: "Enterprise storage or NAS/SAN backend, for capacity, path,ACL and snapshot issues." },
  ],
  evidence_required: [
    { id: "previous_logs", label: "Previous container log", description: "CrashLoop scenarios: read first to locate the error before the last exit." },
    { id: "events", label: "Kubernetes Events", description: "Confirm scheduling, mounting, image, probe and admission failures." },
    { id: "workload_spec", label: "Workload Configure", description: "Read image, probes, resources, volumes and security context." },
    { id: "dependency_topology", label: "Dependency topology", description: "Reads CMDB, call traces and cross-cluster middleware data flows." },
    { id: "db_connectivity", label: "Database connectivity", description: "Confirm instances, listening ports, account permissions and network paths." },
    { id: "db_slow_queries", label: "Slow SQL Evidence", description: "Reads slow SQL, execution plans and hot table info." },
    { id: "db_locks", label: "Lock waits / Long transactions", description: "Confirm blocking sessions, lock waits, long transactions and impact scope." },
    { id: "db_replication", label: "Replication / HA Status", description: "Confirm replication, lag, read-only, failover and sync status." },
    { id: "db_capacity", label: "Database capacity", description: "Check tablespaces, disks, connection count, memory and log space." },
    { id: "vm_agent_status", label: "Host Agent Status", description: "Confirm whether the monitoring, cloud assistant, virtualization Agent or security Agent is online." },
    { id: "vm_system_metrics", label: "Host system metrics", description: "Reads CPU, memory, disk,IO, network and file handles." },
    { id: "vm_service_status", label: "System service status", description: "Reads systemd / Windows Service status and recent errors." },
    { id: "vm_disk_usage", label: "Host disk usage", description: "Confirm filesystem,inode, mount points, growing directories and expansion capability." },
  ],
  success_criteria: [
    { id: "pod_ready", label: "Pod Ready", description: "Target Pod passes readiness and remains stable." },
    { id: "rollout_complete", label: "Rollout complete", description: "All desired replicas available,generation converged." },
    { id: "restart_count_stable", label: "Restart count stable", description: "Restart count stops growing within the observation window." },
    { id: "error_rate_recovered", label: "Error rate recovered", description: "Error rate back within SLO or the pre-change baseline." },
    { id: "db_connection_recovered", label: "Database connection recovered", description: "Business connection success rate and instance connection count are back in the safe range." },
    { id: "db_replication_caught_up", label: "Replication caught up", description: "Replication lag back within threshold,HA status normal." },
    { id: "db_slow_query_reduced", label: "Slow SQL reduced", description: "Slow queries and lock waits have subsided; core SQL no longer blocks the business." },
    { id: "vm_agent_online", label: "Host Agent Online", description: "monitoring, virtualization or cloud assistant Agent back online." },
    { id: "vm_service_active", label: "Services running normally", description: "Key services active/running, business probes recovered." },
    { id: "vm_disk_pressure_relieved", label: "Disk pressure relieved", description: "disk,inode or mount point capacity back within safe thresholds." },
  ],
  script_triggers: [
    { id: "symptom_matched", label: "Exact symptom match", description: "Logs, events or alerts hit the Skill symptom keywords." },
    { id: "required_evidence_collected", label: "Required evidence complete", description: "This Skill has collected all the selected required evidence." },
    { id: "root_cause_confirmed", label: "Root cause confirmed", description: "The evidence score reached the confirmation threshold; never execute on guesswork." },
    { id: "manual_confirmation", label: "Human confirmation required", description: "Operators review the impact and parameters, then click confirm." },
  ],
};

const fallbackActionOptions: SkillChoice[] = [
  { id: "apply_manifest", label: "Apply Kubernetes YAML", description: "Create or update any Kubernetes API resources.", risk: "high", when_to_use: "AI has generated full YAML. ", operator_note: "Show the full YAML and the diff, then confirm step by step." },
  { id: "patch_resource", label: "Modify Kubernetes Resources", description: "Patch Workload, ConfigMap, Secret, PV/PVC and other resources.", risk: "high", when_to_use: "Locked apiVersion, kind, namespace, name and minimal Patch. ", operator_note: "The original object snapshot must be saved." },
  { id: "delete_resource", label: "Delete Kubernetes Resources", description: "Delete one explicit target resource.", risk: "high", when_to_use: "Evidence proves deletion is necessary and impact is contained.", operator_note: "Recovery snapshots must be shown with step-by-step confirmation." },
  { id: "run_shell", label: "Run platform Shell", description: "In OpsForge runtime environment, execute full commands.", risk: "high", when_to_use: "Skill explicitly requires platform-side commands.", operator_note: "Step-by-step confirmation, timeouts, output audit." },
  { id: "exec_pod", label: "Run Pod commands", description: "Enter the specified Pod/container to execute commands.", risk: "high", when_to_use: "Forensics or remediation must happen inside the container.", operator_note: "Show the full command and target, then confirm step by step." },
  { id: "exec_node", label: "Run node commands", description: "Run commands via the controlled node executor.", risk: "high", when_to_use: "Remediation must happen on the specified Kubernetes node.", operator_note: "Privileged and high risk; confirm step by step and audit." },
  { id: "patch_workload", label: "Modify Workload Configure", description: "Fix image, probes, resources, replicas, environment variables or security context.", risk: "medium", when_to_use: "Evidence confirms Deployment, StatefulSet or DaemonSet template misconfiguration.", operator_note: "Show the diff before execution; the original template can be restored for rollback." },
  { id: "restart", label: "Rolling-restart components", description: "Trigger a controlled rolling restart without modifying Workload configuration.", risk: "medium", when_to_use: "Configuration correct but the process is stuck, connections not refreshed or a restart is needed Pod. ", operator_note: "Does not fix misconfigurations; confirm replicas and PDB Security" },
  { id: "scale_out", label: "Increase replicas", description: "Increase within platform limits Workload replicas.", risk: "medium", when_to_use: "CPU, Traffic or concurrency evidence proves insufficient capacity.", operator_note: "Watch resource quotas and downstream dependency capacity." },
  { id: "recreate_pod", label: "Recreate abnormal Pod", description: "Delete a single abnormal Pod, the controller rebuilds it from the original template.", risk: "medium", when_to_use: "Only a single Pod is abnormal while the template and other replicas are normal.", operator_note: "Not suitable for template-level or storage-level faults." },
  { id: "rollback_workload", label: "Rollback Workload", description: "Roll back to an actually observed stable image or template revision. ", risk: "high", when_to_use: "The fault is highly correlated with a recent release and a stable rollback point exists.", operator_note: "High risk; human confirmation required." },
  { id: "create_pvc", label: "Create missing PVC", description: "Create per the approved storage policy Workload the missing PVC. ", risk: "high", when_to_use: "Workload explicitly references a nonexistent PVC, capacity and access modes confirmed.", operator_note: "Do not let the LLM fabricate StorageClass and capacity policy." },
  { id: "create_pv", label: "Create static PV", description: "Create static from the storage admin-approved template PV. ", risk: "high", when_to_use: "Dynamic provisioning unavailable and backend path and reclaim policy approved.", operator_note: "Never fabricate NFS, LUN or directory paths." },
  { id: "patch_workload_volume", label: "Fix volume references", description: "Fix Workload PVC, volume or mount references.", risk: "high", when_to_use: "Full storage chain evidence proves the original volume reference was wrong.", operator_note: "The original configuration must be saved as a rollback point." },
  { id: "patch_service", label: "Fix Service", description: "Fix selector, port or targetPort mismatch.", risk: "high", when_to_use: "Service has no Endpoint, , and evidence confirms the configuration mismatch.", operator_note: "Wrong changes create a traffic black hole." },
  { id: "patch_service_account", label: "Fix ServiceAccount", description: "Bind the enterprise-approved imagePullSecret. ", risk: "medium", when_to_use: "Image pull failed and an approved credential reference is missing.", operator_note: "Does not read or modify Secret plaintext." },
  { id: "create_configmap", label: "Restore ConfigMap", description: "Restore missing from operator-approved templates ConfigMap. ", risk: "high", when_to_use: "Workload referenced configuration is missing and an approved template exists.", operator_note: "Do not let the LLM generate production configuration values on its own." },
  { id: "patch_hpa", label: "Adjust HPA range", description: "Adjust HPA minimum and maximum replicas.", risk: "medium", when_to_use: "HPA min/max limits block sensible scaling; metric semantics are normal.", operator_note: "Does not modify HPA metric algorithms." },
  { id: "expand_pvc", label: "Expand PVC", description: "Expand online-expandable bound PVC. ", risk: "high", when_to_use: "Volume capacity approaching its limit and StorageClass supports expansion.", operator_note: "Usually irreversible; verify backups and the filesystem." },
  { id: "cordon_node", label: "Cordon node", description: "Stop scheduling new Pod. ", risk: "high", when_to_use: "The node clearly has pressure,NotReady or hardware faults.", operator_note: "Does not automatically migrate existing Pod. " },
  { id: "evict_pod", label: "Controlled eviction Pod", description: "Via Eviction API Migrate Pod, and respects PDB. ", risk: "high", when_to_use: "Workloads need migration after node maintenance or cordoning.", operator_note: "High risk and requires human confirmation." },
  { id: "uncordon_node", label: "Restore node scheduling", description: "Return recovered nodes to scheduling.", risk: "high", when_to_use: "Node Ready, pressure and system components have all recovered.", operator_note: "Health verification must complete before recovery." },
  { id: "patch_pdb", label: "Fix PDB", description: "Fix disruption budgets causing release or eviction deadlocks.", risk: "high", when_to_use: "PDB deadlocks with the replica count and business availability evidence is sufficient.", operator_note: "Keep observing available replicas and SLO. " },
  { id: "db_expand_storage", label: "Expand database storage", description: "Via DBA/storage controlled executor to expand database tablespaces or disks.", risk: "high", when_to_use: "Database capacity evidence reached the threshold; backup and expansion strategy confirmed.", operator_note: "Usually irreversible; change records and capacity approvals must be retained." },
  { id: "db_kill_session", label: "Terminate blocking sessions", description: "Terminate database sessions confirmed to be blocking the business.", risk: "high", when_to_use: "Lock wait, long transaction and session origin evidence is complete.", operator_note: "Must show sessions,SQL, business impact and rollback notes." },
  { id: "db_failover", label: "Database primary/standby switchover", description: "Per HA plan, trigger database failover.", risk: "high", when_to_use: "Primary failure or replication path abnormal, and standby nodes healthy.", operator_note: "Requires double confirmation of RPO/RTO, read-only status and failback plan." },
  { id: "db_apply_parameter", label: "Adjust database parameters", description: "Adjust database runtime parameters per the approved template.", risk: "high", when_to_use: "Evidence proves the parameters caused connection, lock or performance faults.", operator_note: "Do not let the LLM fabricate production parameter values." },
  { id: "db_restart_instance", label: "Restart database instance", description: "Restart the database instance via the controlled executor.", risk: "high", when_to_use: "Use only when HA HA, , maintenance window, backup and impact scope are all confirmed.", operator_note: "High risk; usually a last resort." },
  { id: "vm_restart_service", label: "Restart host service", description: "Restart the specified system service on a VM or host.", risk: "medium", when_to_use: "Service process abnormal; configuration, dependencies, disks and permissions confirmed.", operator_note: "The service name and recovery probe must be specified." },
  { id: "vm_expand_disk", label: "Expand host disk", description: "Expand the virtual disk and grow the filesystem.", risk: "high", when_to_use: "disk or inode pressure threshold reached; snapshots and mount points confirmed.", operator_note: "Requires external virtualization/or cloud platform executor." },
  { id: "vm_reboot", label: "Restart VM", description: "Perform a controlled restart of the faulty host.", risk: "high", when_to_use: "kernel,Agent, or system services cannot recover, and business redundancy is confirmed.", operator_note: "Must be double-confirmed as a high-risk action." },
  { id: "middleware_rebalance", label: "Middleware rebalance", description: "For Kafka/MQ and similar middleware to rebalance partitions or instances.", risk: "high", when_to_use: "Consumer lag,Broker pressure or partition skew evidence is sufficient.", operator_note: "Rate limiting, a maintenance window and a rollback strategy are required." },
  { id: "storage_expand_volume", label: "Expand storage volume", description: "Expand enterprise storage volumes via the storage controlled executor.", risk: "high", when_to_use: "Storage pools, volumes, mappings and business mount relationships verified.", operator_note: "The capacity policy must be approved by the storage team." },
  { id: "network_apply_policy", label: "Adjust network policy", description: "Use the network controlled executor to modify an explicit ACL or security policies.", risk: "high", when_to_use: "Policy hits and path evidence confirm the rule is the direct root cause.", operator_note: "Shows subnets, business impact, structured diff and rollback snapshot." },
  { id: "network_switch_route", label: "Switch network route", description: "Switch the faulty path to a verified backup next hop.", risk: "high", when_to_use: "Path, redundancy and convergence evidence is complete.", operator_note: "Both directions and the blast radius must be assessed." },
  { id: "network_update_load_balancer", label: "Adjust load balancing / DNS", description: "Modify listeners, member pools, weights or DNS records.", risk: "high", when_to_use: "Health check or resolution evidence confirms the ingress configuration is abnormal.", operator_note: "Must retain members, weights,TTL and original configuration." },
  { id: "network_restore_interface", label: "Restore interface / Link", description: "Restore interfaces,VLAN or link aggregation configuration.", risk: "high", when_to_use: "Interface status and error counters prove the link configuration is abnormal.", operator_note: "Redundant paths and out-of-band management must be confirmed." },
  { id: "infra_run_approved_action", label: "Execute approved infrastructure actions", description: "Invoke enterprise standard actions registered with external executors.", risk: "high", when_to_use: "Non- K8s objects require out-of-platform actions, and the actions are registered with enterprise executors.", operator_note: "The platform only passes structured plans and never executes arbitrary commands." },
];

function createEmptySkillForm() {
  return {
    id: "",
    name: "",
    category: "runtime",
    summary: "",
    symptoms: "",
    applies_to: ["Pod", "Deployment", "StatefulSet", "Service"],
    evidence_required: ["previous_logs", "events", "workload_spec"],
    diagnostic_steps: "",
    allowed_actions: ["patch_workload", "recreate_pod"],
    success_criteria: ["pod_ready", "restart_count_stable"],
    risk: "medium",
    owner: "",
    script_enabled: false,
    script_id: "",
    script_trigger_conditions: ["required_evidence_collected", "root_cause_confirmed", "manual_confirmation"],
    script_trigger_description: "",
    script_timeout_seconds: 120,
  };
}

type SkillForm = ReturnType<typeof createEmptySkillForm>;

function splitSkillList(value: string) {
  return value.split(/[\n,, ]+/).map((item) => item.trim()).filter(Boolean);
}

function SkillMultiSelect({
  title,
  selected,
  options,
  onChange,
  onInspect,
  hint,
}: {
  title: string;
  selected: string[];
  options: SkillChoice[];
  onChange: (value: string[]) => void;
  onInspect: (option: SkillChoice, title: string) => void;
  hint: string;
}) {
  function toggle(id: string) {
    onChange(selected.includes(id) ? selected.filter((item) => item !== id) : [...selected, id]);
  }
  const selectedOptions = selected.map((id) => options.find((item) => item.id === id) || { id, label: id });
  return <div className="skill-multiselect">
    <div className="skill-field-title"><span>{title}</span><small>Multi-select · {selected.length} items</small></div>
    <details>
      <summary>{selected.length ? selectedOptions.slice(0, 3).map((item) => item.label || item.name || item.id).join(", ") + (selected.length > 3 ? ` and ${selected.length} items` : "") : hint}<ChevronRight size={14} /></summary>
      <div className="skill-option-menu">
        {options.map((option) => <div className={selected.includes(option.id) ? "selected" : ""} key={option.id}>
          <label><input type="checkbox" checked={selected.includes(option.id)} onChange={() => toggle(option.id)} /><span><b>{option.label || option.name || option.id}</b><small>{option.description || option.when_to_use || option.id}</small></span></label>
          <button type="button" onClick={() => onInspect(option, title)} title={`View${option.label || option.id}Description`}><Eye size={14} /></button>
        </div>)}
      </div>
    </details>
    <div className="skill-selected-chips">
      {selectedOptions.map((option) => <button type="button" key={option.id} onClick={() => toggle(option.id)} title="Click to remove">{option.label || option.name || option.id}<X size={11} /></button>)}
    </div>
  </div>;
}

export function OpsSkillsPage() {
  const [skills, refreshSkills] = useAsync<any>(() => apiGet("/api/ops/skills"), []);
  const [records, refreshRecords] = useAsync<any>(() => apiGet("/api/ops/records?limit=100"), []);
  const [capabilities] = useAsync<any>(() => apiGet("/api/ops/capabilities"), []);
  const [form, setForm] = useState<SkillForm>(() => createEmptySkillForm());
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  const [matchQuestion, setMatchQuestion] = useState("Pod CrashLoopBackOff, previous log Hint permission denied, Mount PVC and fails to start");
  const [match, setMatch] = useState<ApiState<any>>({ loading: false });
  const [inspected, setInspected] = useState<{ title: string; option: SkillChoice } | null>(null);
  const [importing, setImporting] = useState(false);
  const importInput = useRef<HTMLInputElement>(null);
  const actions = (list(capabilities.data?.actions).length ? list(capabilities.data?.actions) : fallbackActionOptions) as SkillChoice[];
  const optionCatalog = capabilities.data?.skill_options || fallbackSkillOptions;
  const appliesToOptions = (list(optionCatalog.applies_to).length ? list(optionCatalog.applies_to) : fallbackSkillOptions.applies_to) as SkillChoice[];
  const evidenceOptions = (list(optionCatalog.evidence_required).length ? list(optionCatalog.evidence_required) : fallbackSkillOptions.evidence_required) as SkillChoice[];
  const successOptions = (list(optionCatalog.success_criteria).length ? list(optionCatalog.success_criteria) : fallbackSkillOptions.success_criteria) as SkillChoice[];
  const scriptTriggerOptions = (list(optionCatalog.script_triggers).length ? list(optionCatalog.script_triggers) : fallbackSkillOptions.script_triggers) as SkillChoice[];
  const approvedScripts = list(capabilities.data?.approved_scripts) as SkillChoice[];
  const selectedScript = approvedScripts.find((item) => item.id === form.script_id);

  function update<K extends keyof SkillForm>(key: K, value: SkillForm[K]) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  function inspectOption(option: SkillChoice, title: string) {
    setInspected({ title, option });
  }

  function editSkill(skill: any) {
    const scriptPolicy = skill.script_policy || {};
    setForm({
      id: skill.id || "",
      name: skill.name || "",
      category: skill.category || "runtime",
      summary: skill.summary || "",
      symptoms: list(skill.symptoms).join("\n"),
      applies_to: list(skill.applies_to),
      evidence_required: list(skill.evidence_required),
      diagnostic_steps: list(skill.diagnostic_steps).join("\n"),
      allowed_actions: list(skill.allowed_actions),
      success_criteria: list(skill.success_criteria),
      risk: skill.risk || "medium",
      owner: skill.owner || "",
      script_enabled: Boolean(scriptPolicy.enabled),
      script_id: scriptPolicy.script_id || "",
      script_trigger_conditions: list(scriptPolicy.trigger_conditions),
      script_trigger_description: scriptPolicy.trigger_description || "",
      script_timeout_seconds: Number(scriptPolicy.timeout_seconds || 120),
    });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  async function saveSkill() {
    setSaving(true);
    setMessage("");
    try {
      await apiPost("/api/ops/skills", {
        id: form.id,
        name: form.name,
        category: form.category,
        summary: form.summary,
        symptoms: splitSkillList(form.symptoms),
        applies_to: form.applies_to,
        evidence_required: form.evidence_required,
        diagnostic_steps: splitSkillList(form.diagnostic_steps),
        allowed_actions: form.allowed_actions,
        success_criteria: form.success_criteria,
        risk: form.risk,
        owner: form.owner,
        script_policy: {
          enabled: form.script_enabled,
          script_id: form.script_enabled ? form.script_id : "",
          trigger_conditions: form.script_enabled ? form.script_trigger_conditions : [],
          trigger_description: form.script_enabled ? form.script_trigger_description : "",
          timeout_seconds: form.script_timeout_seconds,
          require_confirmation: true,
        },
      });
      setForm(createEmptySkillForm());
      setMessage("Skill Saved; it will participate in SRE Run and AI inspection auto-matching.");
      refreshSkills();
    } catch (error: any) {
      setMessage(error.message);
    } finally {
      setSaving(false);
    }
  }

  async function disableSkill(skill: any) {
    setMessage("");
    try {
      await apiPost(`/api/ops/skills/${encodeURIComponent(skill.id)}/delete`, {});
      setMessage(skill.builtin ? "Built-in Skill Disabled." : "Custom Skill Deleted.");
      refreshSkills();
    } catch (error: any) {
      setMessage(error.message);
    }
  }

  async function testMatch() {
    setMatch({ loading: true });
    try {
      setMatch({ loading: false, data: await apiPost("/api/ops/skills/match", { question: matchQuestion, top_k: 5 }) });
    } catch (error: any) {
      setMatch({ loading: false, error: error.message });
    }
  }

  async function importSkill(file?: File) {
    if (!file) return;
    setImporting(true);
    setMessage("");
    try {
      const body = new FormData();
      body.append("file", file);
      const response = await fetch("/api/ops/skills/import", { method: "POST", body, headers: adminAuthHeaders({ Accept: "application/json" }) });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : `${response.status} ${response.statusText}`);
      invalidateApiCache("/api/ops/skills");
      invalidateApiCache("/api/ops/capabilities");
      setMessage(data.message || `Imported ${list(data.imported).length} standard Agent Skill. `);
      refreshSkills();
    } catch (error: any) {
      setMessage(error.message);
    } finally {
      setImporting(false);
      if (importInput.current) importInput.current.value = "";
    }
  }

  function exportSkill(skill: any) {
    window.location.assign(`/api/ops/skills/${encodeURIComponent(skill.id)}/export`);
  }

  async function deleteRecord(record: any) {
    if (!window.confirm(`Confirm deleting this ops record ${record.id}? Aggregated Skill statistics are not deleted along with individual records.`)) return;
    try {
      await apiDelete(`/api/ops/records/${encodeURIComponent(record.id)}`);
      refreshRecords();
    } catch (error: any) {
      setMessage(error.message);
    }
  }

  return <div className="skill-workbench">
    <div className="surface">
      <SectionHead icon={BrainCircuit} title="Ops Skill Injection" meta="Saving generates a standard SKILL.md, reusable across agents." action={<div className="skill-head-actions"><input ref={importInput} type="file" accept=".zip,application/zip" hidden onChange={(event) => importSkill(event.target.files?.[0])} /><button className="ghost" onClick={() => importInput.current?.click()} disabled={importing}>{importing ? <Loader2 className="spin" size={15} /> : <Upload size={15} />}Import Skill</button><button className="ghost" onClick={refreshSkills}><RefreshCcw size={15} />Refresh</button></div>} />
      <div className="skill-form">
        <label>Skill Name<input value={form.name} onChange={(event) => update("name", event.target.value)} placeholder="For example:PVC Pending Static PV Restore" /></label>
        <label>Category<select value={form.category} onChange={(event) => update("category", event.target.value)}><option value="runtime">Runtime</option><option value="database">Database</option><option value="virtual_machine">Virtual machine / Host</option><option value="middleware">Middleware</option><option value="storage">Storage</option><option value="network">Network</option><option value="release">Release</option><option value="security">safety.</option><option value="cloud">Cloud resources</option><option value="custom">Custom</option></select></label>
        <label>Risk<select value={form.risk} onChange={(event) => update("risk", event.target.value)}><option value="low">low</option><option value="medium">medium</option><option value="high">high</option></select></label>
        <label>Owner<input value={form.owner} onChange={(event) => update("owner", event.target.value)} placeholder="Team or name" /></label>
        <label className="span-two">One-line description<textarea value={form.summary} onChange={(event) => update("summary", event.target.value)} placeholder="What scenario does this experience address,AI when should the AI consider it; can be K8s, databases, VMs, storage or middleware." /></label>
        <label>Symptom keywords<textarea value={form.symptoms} onChange={(event) => update("symptoms", event.target.value)} placeholder="One per line, e.g. FailedMount, permission denied, ImagePullBackOff, tablespace exhaustion, lock waits, full host disk" /></label>
        <label>Diagnostic steps<textarea value={form.diagnostic_steps} onChange={(event) => update("diagnostic_steps", event.target.value)} placeholder="Write it like a real ops runbook: one step per line." /></label>
        <SkillMultiSelect title="Applies to" selected={form.applies_to} options={appliesToOptions} onChange={(value) => update("applies_to", value)} onInspect={inspectOption} hint="Select K8s, database, VM, middleware, storage or cloud resource objects" />
        <SkillMultiSelect title="Evidence required" selected={form.evidence_required} options={evidenceOptions} onChange={(value) => update("evidence_required", value)} onInspect={inspectOption} hint="Select the real evidence that must be read before execution" />
        <SkillMultiSelect title="Allowed actions" selected={form.allowed_actions} options={actions} onChange={(value) => update("allowed_actions", value)} onInspect={inspectOption} hint="Select controlled actions that pass platform gates" />
        <SkillMultiSelect title="Recovery criteria" selected={form.success_criteria} options={successOptions} onChange={(value) => update("success_criteria", value)} onInspect={inspectOption} hint="Choose how to objectively judge that the issue has recovered" />
        <div className="skill-script-policy span-two">
          <div className="skill-script-header">
            <div><ShieldCheck size={16} /><span><strong>Enterprise-approved scripts</strong><small>Optional capability; the script body never enters Skill</small></span></div>
            <label className="skill-toggle"><input type="checkbox" checked={form.script_enabled} onChange={(event) => update("script_enabled", event.target.checked)} /><i /><span>{form.script_enabled ? "Allowed as candidate" : "No script"}</span></label>
          </div>
          {form.script_enabled && <div className="skill-script-body">
            <label>Approved script<select value={form.script_id} onChange={(event) => update("script_id", event.target.value)}>
              <option value="">Select ConfigMap registered scripts</option>
              {approvedScripts.filter((item: any) => item.enabled !== false).map((item) => <option key={item.id} value={item.id}>{item.name || item.id} · {item.risk || "high"}</option>)}
            </select></label>
            <div className="script-inspect">
              <button type="button" className="ghost tiny" disabled={!selectedScript} onClick={() => selectedScript && inspectOption(selectedScript, "Enterprise-approved scripts")}><Eye size={13} />View script notes</button>
              {!approvedScripts.length && <small>Not configured yet OPS_APPROVED_SCRIPTS_JSON, Cannot save in script mode.</small>}
            </div>
            <SkillMultiSelect title="Script trigger conditions" selected={form.script_trigger_conditions} options={scriptTriggerOptions} onChange={(value) => update("script_trigger_conditions", value)} onInspect={inspectOption} hint="Select trigger thresholds that must all be met" />
            <label>Max execution time<select value={form.script_timeout_seconds} onChange={(event) => update("script_timeout_seconds", Number(event.target.value))}><option value={30}>30 seconds</option><option value={60}>60 seconds</option><option value={120}>120 seconds</option><option value={300}>300 seconds</option><option value={600}>600 seconds</option></select></label>
            <label className="span-two">Specific trigger scenario<textarea value={form.script_trigger_description} onChange={(event) => update("script_trigger_description", event.target.value)} placeholder="For example:Pod consecutive 3 times CrashLoop, previous log clearly shows permission denied, PVC is Bound, and securityContext when inconsistent with storage directory permissions, the script may be invoked; never trigger on user description alone." /></label>
            <div className="skill-script-guard span-two"><ShieldCheck size={15} /><span>Scripts must first be ConfigMap registered in the approved directory. On a Skill match, it only becomes a candidate; full evidence, impact checks, human confirmation, timeout control and execution audit are still required.</span></div>
          </div>}
        </div>
        {inspected && <div className="skill-info-panel span-two">
          <header><div><Eye size={15} /><span><small>{inspected.title}</small><strong>{inspected.option.label || inspected.option.name || inspected.option.id}</strong></span></div><button type="button" onClick={() => setInspected(null)} title="Close details"><X size={16} /></button></header>
          <p>{inspected.option.description || inspected.option.when_to_use || "No detailed description yet."}</p>
          <div>
            {inspected.option.when_to_use && <span><b>When to use</b>{inspected.option.when_to_use}</span>}
            {inspected.option.operator_note && <span><b>Operator notes</b>{inspected.option.operator_note}</span>}
            {inspected.option.risk && <span><b>Risk level</b>{inspected.option.risk}</span>}
            {typeof inspected.option.auto_allowed === "boolean" && <span><b>Auto-execute</b>{inspected.option.auto_allowed ? "Allowed when gates pass" : "Human confirmation required"}</span>}
            {inspected.option.rollback && <span><b>Rollback method</b>{inspected.option.rollback}</span>}
            {list(inspected.option.allowed_targets).length > 0 && <span><b>Allowed objects</b>{list(inspected.option.allowed_targets).join(", ")}</span>}
            {list(inspected.option.required_evidence).length > 0 && <span><b>Script prerequisite evidence</b>{list(inspected.option.required_evidence).join(", ")}</span>}
          </div>
        </div>}
        <div className="skill-portability-note span-two"><Workflow size={15} /><span><strong>Compatible with Agent Skills open specification</strong><small>The platform will generate SKILL.md, agents/openai.yaml and references/ops-policy.yaml; Existing evidence gates and execution approvals stay unchanged.</small></span></div>
        <button className="primary span-two" onClick={saveSkill} disabled={saving || !form.name.trim()}>{saving ? <Loader2 className="spin" size={15} /> : <CheckCircle2 size={15} />}Save and generate Skill package</button>
        {message && <div className={message.includes("is") ? "success-box span-two" : "inline-error span-two"}>{message}</div>}
      </div>
    </div>
    <div className="surface">
      <SectionHead icon={Search} title="Match test" meta="Simulate AI How to choose expert experience" />
      <div className="skill-match-box">
        <textarea value={matchQuestion} onChange={(event) => setMatchQuestion(event.target.value)} />
        <button className="primary" onClick={testMatch} disabled={match.loading}>{match.loading ? <Loader2 className="spin" size={15} /> : <Sparkles size={15} />}Test match</button>
      </div>
      {match.error && <div className="inline-error">{match.error}</div>}
      <div className="skill-match-list">
        {list(match.data?.matches).map((item: any) => <div className="skill-card matched" key={item.skill?.id}><span>{Math.round(Number(item.confidence || 0) * 100)}%</span><strong>{item.skill?.name}</strong><p>{item.why}</p><small>{list(item.matched_terms).slice(0, 8).join(" / ")}</small></div>)}
      </div>
    </div>
    <div className="surface span-two">
      <SectionHead icon={TerminalSquare} title="Skill Library" meta={`${skills.data?.summary?.enabled || 0}/${skills.data?.summary?.total || 0} enabled · ${skills.data?.summary?.candidates || 0} Pending review`} />
      {skills.error && <div className="inline-error">{skills.error}</div>}
      <div className="skill-grid">
        {list(skills.data?.skills).map((skill: any) => <article className={`skill-card ${skill.enabled ? "" : "disabled"}`} key={skill.id}>
          <div><span>{skill.lifecycle === "candidate" ? "Candidate pending review" : skill.category} · {skill.skill_type || "recovery"} · {skill.risk} · v{skill.version || "1.0.0"}</span><strong>{skill.name}</strong></div>
          <p>{skill.summary}</p>
          {list(skill.dimensions).length > 0 && <div className="chips">{list(skill.dimensions).map((item: any) => <span key={item}>{item}</span>)}</div>}
          {list(skill.progressive_evidence).length > 0 && <small>Progressive evidence collection:{list(skill.progressive_evidence).map((item: any) => item.stage).join(" → ")}</small>}
          <div className="chips">{list(skill.allowed_actions).slice(0, 4).map((item: any) => <span key={item}>{item}</span>)}</div>
          {skill.script_policy?.enabled && <div className="skill-script-badge"><TerminalSquare size={13} /><span>Approved script:{skill.script_policy.script_id}</span></div>}
          <footer><small>{skill.builtin ? "Built-in" : skill.lifecycle === "candidate" ? "AI distilled from successful recoveries" : "Custom"} · {skill.owner || "operator"} · {skill.execution_model === "executable_builtin_skill" ? `Built-in executable Handler: Handler: ${skill.runtime_handler}` : skill.execution_ready ? "Executable action mapping" : "Instruction-based"}</small><div><button className="ghost tiny" onClick={() => exportSkill(skill)} title="Export standard Agent Skill ZIP"><Download size={13} />Export</button><button className="ghost tiny" onClick={() => editSkill(skill)}>{skill.lifecycle === "candidate" ? "Review and publish" : "Edit"}</button><button className="ghost tiny" onClick={() => disableSkill(skill)}>{skill.builtin ? "Disable" : "Delete"}</button></div></footer>
        </article>)}
      </div>
    </div>
    <div className="surface span-two">
      <SectionHead
        icon={FileClock}
        title="Ops Records and Skill Effectiveness"
        meta={`Retained for ${records.data?.retention_days || 365} days · ranked by successfully resolved issues; matches are deduplicated by fault`}
        action={<div className="skill-head-actions"><button className="ghost" onClick={() => window.location.assign("/api/ops/records/export?limit=1000")}><Download size={14} />Export</button><button className="ghost" onClick={refreshRecords}><RefreshCcw size={14} />Refresh</button></div>}
      />
      <div className="skill-stat-grid">
        {list(records.data?.skill_stats?.skills).map((item: any) => <article key={item.skill_id}>
          <strong>{item.skill_name}</strong><small>{item.skill_id}</small>
          <div className="skill-effectiveness-primary">
            <span>Issues solved<b>{item.incidents_resolved || 0}</b></span>
            <span>Issues handled<b>{item.incidents_handled || 0}</b></span>
            <span>Recovery success rate<b>{item.success_rate == null ? "None yet" : `${Math.round(Number(item.success_rate) * 100)}%`}</b></span>
          </div>
          <div><span>Dedup matches<b>{item.matched || 0}</b></span><span>Selected<b>{item.selected || 0}</b></span><span>Generate plan<b>{item.planned || 0}</b></span><span>Approval<b>{item.approval_requested || 0}</b></span><span>Real actions<b>{item.executed || 0}</b></span><span>Action succeeded<b>{item.succeeded || 0}</b></span><span>Failed stage<b>{item.failed || 0}</b></span><span>Rollback<b>{item.rolled_back || 0}</b></span></div>
        </article>)}
      </div>
      <div className="ops-record-list">
        {list(records.data?.items).map((record: any) => <article key={record.id}>
          <div><StatusPill status={record.status || "unknown"} /><strong>{record.target || record.id}</strong><small>{record.cluster || "-"} / {record.namespace || "-"} · {timeText(record.created_at)}</small></div>
          <p>{record.message || record.stage}{record.result?.verification?.residual_risk ? ` · Residual risk:${record.result.verification.residual_risk}` : ""}</p>
          <footer><span>{list(record.history).length} rounds · {list(record.events).length} events</span><button className="ghost tiny" onClick={() => deleteRecord(record)} disabled={["queued", "running", "awaiting_approval", "cancelling", "resume_pending"].includes(record.status)}><Trash2 size={12} />Delete</button></footer>
        </article>)}
        {!list(records.data?.items).length && <Empty text="After an ops execution completes, sanitized evidence, approvals,Skill and verification records." />}
      </div>
    </div>
  </div>;
}

function flatten(value: any, prefix = "", rows: Array<{ label: string; value: string }> = []) {
  if (rows.length >= 9) return rows;
  if (Array.isArray(value)) { rows.push({ label: prefix || "items", value: value.length ? value.slice(0, 3).map((item) => Array.isArray(item) ? item.join(" → ") : typeof item === "object" ? Object.values(item).join(" · ") : String(item)).join("; ") : "0 items" }); return rows; }
  if (value && typeof value === "object") { Object.entries(value).forEach(([key, item]) => flatten(item, prefix ? `${prefix}.${key}` : key, rows)); return rows; }
  if (prefix) rows.push({ label: prefix.split(".").pop()!.replaceAll("_", " "), value: value === undefined || value === null || value === "" ? "-" : String(value) });
  return rows;
}

export function AlgorithmsPage() {
  const [state, refresh] = useAsync<any>(() => apiGet("/api/algorithms/workbench"), []);
  const cases = list(state.data?.cases);
  const decisions = list(state.data?.recent_decisions);
  return <div className="unified-page"><div className="page-commandbar"><div className="quiet-note"><BrainCircuit size={15} />Algorithms are shown only in real decision paths, never as static concept displays</div><button className="ghost" onClick={refresh}><RefreshCcw size={15} />Refresh</button></div>
    <div className="algorithm-overview">{list(state.data?.module_map).map((item: any, index: number) => <div className="algorithm-stage" key={item.algorithm}><span>0{index + 1}</span><div><strong>{item.module}</strong><small>{item.algorithm}</small></div><ChevronRight size={16} /><p>{item.effect}</p></div>)}</div>
    {cases.length ? <div className="algorithm-case-grid">{cases.map((item: any) => <div className="surface algorithm-case" key={item.id}><SectionHead icon={Workflow} title={item.title} meta={item.where_used} /><div className="decision-flow"><div><span>Enter evidence</span>{flatten(item.input).map((row) => <b key={row.label}>{row.label}<small>{row.value}</small></b>)}</div><i>→</i><div className="algorithm-core"><BrainCircuit size={22} /><strong>{item.algorithm}</strong></div><i>→</i><div><span>Decision output</span>{flatten(item.output).map((row) => <b key={row.label}>{row.label}<small>{row.value}</small></b>)}</div></div><p className="algorithm-effect">{item.action_effect}</p></div>)}</div> : <div className="surface"><Empty text="After one run of inspection, topology analysis or change gating, real algorithm samples appear here" /></div>}
    <div className="surface"><SectionHead icon={FileClock} title="Decision audit" meta={`${decisions.length} decisions`} />{decisions.length ? <div className="audit-grid">{decisions.slice(0, 12).map((item: any, index: number) => <div key={`${item.timestamp}-${index}`}><StatusPill status="recorded" text={item.algorithm} /><strong>{item.used_by}</strong><p>{item.action_effect}</p><small>{timeText(item.timestamp)}</small></div>)}</div> : <Empty text="No algorithm audit records yet" />}</div>
  </div>;
}

export function SignalsPage() {
  const [cluster, setCluster] = useState("all");
  const [inventory] = useAsync<any>(() => apiGet("/api/rancher/inventory").catch(() => ({ clusters: [] })), []);
  const [metrics, refreshMetrics] = useAsync<any>(() => apiGet(`/api/prometheus/summary?cluster=${encodeURIComponent(cluster)}`), [cluster]);
  const [llm, refreshLlm] = useAsync<any>(() => apiGet("/api/llm-observability?limit=200"), []);
  const [integrations, refreshIntegrations] = useAsync<any>(() => apiGet("/api/integrations"), []);
  const [logs, setLogs] = useState<ApiState<any>>({ loading: false });
  const [traces, setTraces] = useState<ApiState<any>>({ loading: false });
  const [logQuery, setLogQuery] = useState('{namespace=~".+"}');
  const [traceService, setTraceService] = useState("");
  const [selectedCall, setSelectedCall] = useState<any>(null);
  const values = metrics.data?.values || {};
  const summary = llm.data?.summary || {};
  const analytics = llm.data?.analytics || {};
  const weekly = analytics.weekly_analysis || {};
  const langfuse = llm.data?.langfuse || {};
  const clusters = list(inventory.data?.clusters);
  const sources = list(integrations.data?.items).filter((item: any) => item.category === "observability");
  async function queryLogs() {
    setLogs({ loading: true });
    try { setLogs({ loading: false, data: await apiPost("/api/observability/logs", { query: logQuery, limit: 80 }) }); } catch (error: any) { setLogs({ loading: false, error: error.message }); }
  }
  async function queryTraces() {
    setTraces({ loading: true });
    try { setTraces({ loading: false, data: await apiGet(`/api/observability/traces?service=${encodeURIComponent(traceService)}&limit=30`) }); } catch (error: any) { setTraces({ loading: false, error: error.message }); }
  }
  const refresh = () => { refreshMetrics(); refreshLlm(); refreshIntegrations(); };
  const maxDailyTokens = Math.max(1, ...list(analytics.daily_usage).map((item: any) => Number(item.tokens || 0)));
  return <div className="unified-page"><div className="page-commandbar"><div className="scope-control"><span>Metrics scope</span><select value={cluster} onChange={(event) => setCluster(event.target.value)}><option value="all">All clusters</option>{clusters.map((item: any) => <option key={item.id} value={item.id}>{item.name || item.id}</option>)}</select></div><button className="ghost" onClick={refresh}><RefreshCcw size={15} />Refresh</button></div>
    <section className="kpi-grid six"><Kpi label="CPU" value={`${Number(values.cpu_cores || 0).toFixed(2)} C`} detail={metrics.data?.source || "Prometheus"} /><Kpi label="Memory" value={`${(Number(values.memory_bytes || 0) / 1024 / 1024 / 1024).toFixed(2)} GiB`} detail="working set" /><Kpi label="Restarts / 1h" value={values.pod_restarts_1h || 0} /><Kpi label="LLM Calls" value={summary.total || 0} detail={`${summary.failures || 0} failed`} /><Kpi label="Token" value={compactNumber(summary.total_tokens)} detail={`$${Number(summary.estimated_cost_usd || 0).toFixed(4)} · ${compactNumber(summary.input_tokens)} in`} /><Kpi label="P95" value={`${summary.p95_latency_ms || 0} ms`} detail={`${summary.throughput_per_min || 0} req/min`} /></section>
    <section className="unified-grid signals-grid">
      <div className="surface span-two"><SectionHead icon={Activity} title="Signal sources" meta="Metrics · Logs · Traces · LLM" /><div className="integration-strip">{sources.map((item: any) => <div key={item.id}><span className="resource-icon"><Database size={15} /></span><div><strong>{item.name}</strong><small>{item.capability}</small></div><StatusPill status={item.status} /></div>)}</div></div>
      <div className="surface"><SectionHead icon={Gauge} title="Model call distribution" /><div className="mini-bars">{list(analytics.by_model).slice(0, 7).map((item: any) => <div key={item.name}><span>{item.name}</span><i><b style={{ width: `${Math.min(100, Number(item.calls || 0) * 10)}%` }} /></i><strong>{item.calls || 0}</strong></div>)}</div></div>
      <div className="surface span-three langfuse-lens"><SectionHead icon={GitBranch} title="Langfuse Black-box teardown" meta={`${summary.langfuse_traces || 0} traces · ${langfuse.active ? "active" : langfuse.configured ? "configured" : "not configured"}`} /><div className="langfuse-chain">{["User", "Session", "Trace", "Generation", "Tool Call", "Score"].map((item) => <div key={item}><span>{item}</span><small>{item === "User" ? "Operator / Alert" : item === "Session" ? "Incident / Inspection" : item === "Trace" ? "SRE Workflow" : item === "Generation" ? "LLM Tokens" : item === "Tool Call" ? "MCP / Healing" : "Quality Eval"}</small></div>)}</div><div className="quality-strip">{list(analytics.quality_scores).length ? list(analytics.quality_scores).map((item: any) => <div key={item.name}><span>{item.name}</span><i><b style={{ width: `${Math.round(Number(item.avg || 0) * 100)}%` }} /></i><strong>{Math.round(Number(item.avg || 0) * 100)}</strong></div>) : <Empty text="Run SRE Run or an inspection to see Langfuse quality score" />}</div></div>
      <div className="surface span-two"><SectionHead icon={LineChart} title="Daily Token Usage" meta={`${weekly.observed_days || 0} observed days`} /><div className="usage-chart">{list(analytics.daily_usage).length ? list(analytics.daily_usage).map((item: any) => <div key={item.date}><div><i style={{ height: `${Math.max(4, Number(item.tokens || 0) / maxDailyTokens * 100)}%` }} /></div><strong>{compactNumber(item.tokens)}</strong><span>{item.date?.slice(5)}</span></div>) : <Empty text="Once LLM calls exist, daily Token curves are shown." />}</div></div>
      <div className="surface"><SectionHead icon={BrainCircuit} title="Weekly usage forecast" /><div className="weekly-forecast"><div><span>Auto-inspection off</span><strong>{compactNumber(weekly.weekly_tokens_without_auto_inspection)}</strong></div><div><span>Auto-inspection on</span><strong>{compactNumber(weekly.weekly_tokens_with_auto_inspection)}</strong></div><p>Every {weekly.inspection_interval_minutes || 30} min inspection, expected to add {compactNumber(weekly.auto_inspection_extra_tokens)} Token / week</p></div></div>
      <div className="surface"><SectionHead icon={Workflow} title="LLM Data flow" /><div className="flow-list">{list(analytics.data_flows).map((item: any, index: number) => <div key={item.name}><span>{String(index + 1).padStart(2, "0")}</span><strong>{item.name}</strong><small>{item.count} calls</small></div>)}</div></div>
      <div className="surface span-two"><SectionHead icon={FileClock} title="Call audit" meta={`${summary.shown || 0} shown`} /><div className="call-table"><div><span>Time</span><span>Source / Model</span><span>Latency</span><span>Status</span><span /></div>{list(llm.data?.items).slice(0, 80).map((item: any) => <button key={item.id} onClick={() => setSelectedCall(item)}><span>{timeText(item.timestamp)}</span><span>{item.source}<small>{item.llm?.model_profile_id || item.llm?.model}{item.trace_id ? ` · ${String(item.trace_id).slice(0, 10)}` : ""}</small></span><span>{item.latency_ms || 0} ms</span><StatusPill status={item.status || "unknown"} /><Eye size={14} /></button>)}</div></div>
      {selectedCall && <div className="surface span-three"><SectionHead icon={Eye} title="Call details" meta={selectedCall.id} action={<button className="ghost tiny" onClick={() => setSelectedCall(null)}>Close</button>} /><div className="call-detail-grid"><div><span>Input scope</span><pre>{JSON.stringify(selectedCall.metadata || selectedCall.input, null, 2)}</pre></div><div><span>Agent Chain</span><pre>{JSON.stringify(selectedCall.chain || [], null, 2)}</pre></div><div><span>Output summary</span><pre>{JSON.stringify(selectedCall.output || {}, null, 2)}</pre></div></div></div>}
      <div className="surface span-three"><SectionHead icon={HardDrive} title="Log query" meta="Restricted LogQL, read-only access to Loki" /><div className="querybar"><input value={logQuery} onChange={(event) => setLogQuery(event.target.value)} /><button className="primary" onClick={queryLogs} disabled={logs.loading}>{logs.loading ? <Loader2 className="spin" size={15} /> : <Search size={15} />}Query</button></div>{logs.error && <div className="inline-error">{logs.error}</div>}{list(logs.data?.streams).length ? <div className="log-view">{list(logs.data.streams).flatMap((stream: any) => list(stream.values).map((value: any[], index: number) => <div key={`${value[0]}-${index}`}><span>{value[0]}</span><code>{value[1]}</code></div>)).slice(0, 120)}</div> : <Empty text="Configure Loki to correlate and search logs here; no data is fabricated when disconnected" />}</div>
      <div className="surface span-three"><SectionHead icon={GitBranch} title="Trace query" meta="Tempo / TraceQL backend" /><div className="querybar"><input value={traceService} onChange={(event) => setTraceService(event.target.value)} placeholder="service.name, Leave empty to view recent traces" /><button className="primary" onClick={queryTraces} disabled={traces.loading}>{traces.loading ? <Loader2 className="spin" size={15} /> : <Search size={15} />}Query</button></div>{traces.error && <div className="inline-error">{traces.error}</div>}{list(traces.data?.traces).length ? <div className="trace-list">{list(traces.data.traces).map((trace: any, index: number) => <div key={trace.traceID || index}><strong>{trace.rootServiceName || trace.serviceName || "trace"}</strong><code>{trace.traceID}</code><span>{trace.durationMs || trace.duration || "-"} ms</span></div>)}</div> : <Empty text="Configure Tempo and report OTLP Trace to correlate and search call traces" />}</div>
    </section>
  </div>;
}

export function IntegrationsPage() {
  const [state, refresh] = useAsync<any>(() => apiGet("/api/integrations"), []);
  const [cloud] = useAsync<any>(() => apiGet("/api/cloud/adapters"), []);
  const [testing, setTesting] = useState("");
  const [feedback, setFeedback] = useState<{ tone: "ok" | "warn"; text: string } | null>(null);
  const [clusters, refreshClusters] = useAsync<any>(() => apiGet("/api/clusters"), []);
  const [rancherConnection, refreshRancherConnection] = useAsync<any>(() => apiGet("/api/rancher/connection"), []);
  const [connectionMode, setConnectionMode] = useState<"kubeconfig" | "rancher">("kubeconfig");
  const [kubeconfig, setKubeconfig] = useState("");
  const [dynamicToken, setDynamicToken] = useState("");
  const [clusterName, setClusterName] = useState("");
  const [contexts, setContexts] = useState<any[]>([]);
  const [context, setContext] = useState("");
  const [editingClusterId, setEditingClusterId] = useState("");
  const [savingCluster, setSavingCluster] = useState(false);
  const [rancherUrl, setRancherUrl] = useState("");
  const [rancherToken, setRancherToken] = useState("");
  const [rancherVerifySsl, setRancherVerifySsl] = useState(true);
  const [savingRancher, setSavingRancher] = useState(false);
  useEffect(() => {
    const active = rancherConnection.data;
    if (!active) return;
    setRancherUrl((current) => current || active.base_url || "");
    setRancherVerifySsl(active.verify_ssl !== false);
  }, [rancherConnection.data]);
  const groups = [
    ["infrastructure", "Infrastructure", Network],
    ["observability", "Observability", Activity],
    ["collaboration", "Collaboration channel", MessageSquareText],
    ["ai", "AI & Knowledge", BrainCircuit],
  ] as const;
  async function testChannel(channel: string) {
    setTesting(channel); setFeedback(null);
    try {
      await apiPost("/api/integrations/notify/test", { channel });
      setFeedback({ tone: "ok", text: `${channel} Test notification delivered` });
    } catch (error: any) {
      setFeedback({ tone: "warn", text: error.message });
    } finally { setTesting(""); }
  }
  async function inspectKubeconfig(content = kubeconfig) {
    if (!content.trim()) return;
    try {
      const result = await apiPost<any>("/api/clusters/contexts", { kubeconfig: content });
      const values = list(result.contexts);
      setContexts(values);
      setContext(values.find((item: any) => item.current)?.name || values[0]?.name || "");
      setFeedback({ tone: "ok", text: `Detected ${values.length} context` });
    } catch (error: any) { setFeedback({ tone: "warn", text: error.message }); }
  }
  async function importCluster() {
    setSavingCluster(true); setFeedback(null);
    try {
      const result = editingClusterId && !kubeconfig.trim()
        ? await apiPost<any>(`/api/clusters/${encodeURIComponent(editingClusterId)}/token`, { bearer_token: dynamicToken })
        : await apiPost<any>("/api/clusters", { kubeconfig, name: clusterName, context, cluster_id: editingClusterId, bearer_token: dynamicToken || undefined });
      setKubeconfig(""); setDynamicToken(""); setClusterName(""); setContexts([]); setContext(""); setEditingClusterId("");
      refreshClusters();
      setFeedback({ tone: "ok", text: `${result.name} connected and onboarded` });
    } catch (error: any) { setFeedback({ tone: "warn", text: error.message }); }
    finally { setSavingCluster(false); }
  }
  async function removeCluster(id: string, name: string) {
    if (!window.confirm(`Are you sure you want to stop managing cluster "${name}"? Locally encrypted credentials and cache will be deleted as well.`)) return;
    try { await apiDelete(`/api/clusters/${encodeURIComponent(id)}`); refreshClusters(); setFeedback({ tone: "ok", text: `${name} Deleted` }); }
    catch (error: any) { setFeedback({ tone: "warn", text: error.message }); }
  }
  async function connectRancher() {
    setSavingRancher(true); setFeedback(null);
    try {
      const result = await apiPost<any>("/api/rancher/connection", {
        rancher_url: rancherUrl,
        bearer_token: rancherToken,
        verify_ssl: rancherVerifySsl,
      });
      setRancherToken("");
      refreshRancherConnection(); refresh();
      setFeedback({ tone: "ok", text: `Rancher verified and onboarded ${result.cluster_count || 0} clusters` });
    } catch (error: any) { setFeedback({ tone: "warn", text: error.message }); }
    finally { setSavingRancher(false); }
  }
  async function restoreEnvironmentRancher() {
    if (!window.confirm("Delete the page-saved Rancher override configuration and restore the current ConfigMap/Secret? ")) return;
    try {
      const result = await apiDelete<any>("/api/rancher/connection");
      const active = result.active_connection || {};
      setRancherUrl(active.base_url || ""); setRancherToken("");
      setRancherVerifySsl(active.verify_ssl !== false);
      refreshRancherConnection(); refresh();
      setFeedback({ tone: "ok", text: result.message || "Recovered ConfigMap/Secret Configure" });
    } catch (error: any) { setFeedback({ tone: "warn", text: error.message }); }
  }
  const cloudAdapters = list(cloud.data?.available || cloud.data?.adapters);
  return <div className="unified-page"><div className="page-commandbar"><div className="quiet-note"><ShieldCheck size={15} />Credentials are encrypted at rest on the server; the frontend never returns sensitive content</div>{feedback && <span className={`channel-feedback ${feedback.tone}`}>{feedback.text}</span>}<button className="ghost" onClick={refresh}><RefreshCcw size={15} />Detect</button></div>
    <section className="surface">
      <SectionHead
        icon={ServerCog}
        title="Kubernetes Cluster onboarding"
        meta="Select Rancher or encrypted kubeconfig"
        action={<div className="segmented"><button className={connectionMode === "kubeconfig" ? "active" : ""} onClick={() => setConnectionMode("kubeconfig")}><Upload size={13} />Add kubeconfig</button><button className={connectionMode === "rancher" ? "active" : ""} onClick={() => setConnectionMode("rancher")}><Network size={13} />Connection Rancher</button></div>}
      />
      {connectionMode === "kubeconfig" ? <div className="cluster-connect-grid">
        <div className="cluster-connect-form">
          {editingClusterId && <div className="quiet-note"><RefreshCcw size={14} />You can enter only a new Token for an atomic refresh, or upload a full kubeconfig; The original ciphertext is replaced only after verification succeeds.<button className="ghost tiny" onClick={() => { setEditingClusterId(""); setClusterName(""); setDynamicToken(""); }}>Cancel</button></div>}
          <label>Cluster name<input value={clusterName} onChange={(event) => setClusterName(event.target.value)} placeholder="e.g. production cluster" /></label>
          <label>Upload kubeconfig<input type="file" accept=".yaml,.yml,.conf,.config" onChange={async (event) => { const file = event.target.files?.[0]; if (!file) return; const text = await file.text(); setKubeconfig(text); await inspectKubeconfig(text); }} /></label>
          <label>or paste kubeconfig<textarea value={kubeconfig} onChange={(event) => setKubeconfig(event.target.value)} rows={8} placeholder="apiVersion: v1..." /></label>
          <label>Dynamic Bearer Token (Optional)<input type="password" autoComplete="off" value={dynamicToken} onChange={(event) => setDynamicToken(event.target.value)} placeholder="containing exec/auth-provider kubeconfig requires entering the current Token" /><small>Token is encrypted and stored only on the server; the platform does not execute kubeconfig external authentication commands.</small></label>
          <div className="querybar"><button className="ghost" onClick={() => inspectKubeconfig()} disabled={!kubeconfig.trim()}>Reads Context</button>{contexts.length > 0 && <select value={context} onChange={(event) => setContext(event.target.value)}>{contexts.map((item: any) => <option key={item.name} value={item.name}>{item.name}{item.current ? " (Current)" : ""}</option>)}</select>}<button className="primary" onClick={importCluster} disabled={savingCluster || (editingClusterId ? (!dynamicToken.trim() && (!kubeconfig.trim() || !context)) : (!kubeconfig.trim() || !context))}>{savingCluster ? <Loader2 className="spin" size={15} /> : <Upload size={15} />}{editingClusterId && !kubeconfig.trim() ? "Verify and refresh Token" : editingClusterId ? "Verify and update" : "Verify and onboard"}</button></div>
        </div>
        <div className="managed-cluster-list">{list(clusters.data?.items).length ? list(clusters.data.items).map((item: any) => <div key={item.id}><span className="resource-icon"><ServerCog size={16} /></span><div><strong>{item.name}</strong><p>{item.context_name} · Kubernetes {item.version || "Pending verification"}</p><small>{item.node_count || 0} nodes · Last verified {timeText(item.last_checked_at)}</small>{item.last_error && <small className="inline-error">{item.last_error}</small>}</div><StatusPill status={item.status} /><button className="channel-test" onClick={() => { setEditingClusterId(item.id); setClusterName(item.name); setKubeconfig(""); setDynamicToken(""); setContexts([]); setContext(""); }} title="Update kubeconfig or dynamic Token"><Upload size={13} /></button><button className="channel-test" onClick={async () => { await apiPost(`/api/clusters/${encodeURIComponent(item.id)}/verify`, {}); refreshClusters(); }} title="Re-verify"><RefreshCcw size={13} /></button><button className="channel-test danger" onClick={() => removeCluster(item.id, item.name)} title="Delete cluster"><Trash2 size={13} /></button></div>) : <Empty text="has not passed yet kubeconfig onboard the clusters;Rancher integration can still be used in parallel" />}</div>
      </div> : <div className="cluster-connect-grid">
        <div className="cluster-connect-form">
          <div className="quiet-note"><ShieldCheck size={14} />Validate the new connection first and atomically swap runtime configuration; validation failure does not affect the current ConfigMap/Secret. </div>
          <label>Rancher URL<input value={rancherUrl} onChange={(event) => setRancherUrl(event.target.value)} placeholder="https://rancher.example.com" /></label>
          <label>Rancher Bearer Token<input type="password" autoComplete="new-password" value={rancherToken} onChange={(event) => setRancherToken(event.target.value)} placeholder="Enter the new Bearer Token, The server never echoes it back" /></label>
          <label>TLS Validate<select value={rancherVerifySsl ? "true" : "false"} onChange={(event) => setRancherVerifySsl(event.target.value === "true")}><option value="true">Verify Rancher Certificate</option><option value="false">Do not verify certificates (Enterprise self-signed environments only)</option></select></label>
          <div className="querybar"><button className="primary" onClick={connectRancher} disabled={savingRancher || !rancherUrl.trim() || !rancherToken.trim()}>{savingRancher ? <Loader2 className="spin" size={15} /> : <Network size={15} />}{rancherConnection.data?.configured ? "Verify and update Rancher" : "Verify and onboard Rancher"}</button></div>
        </div>
        <div className="rancher-connection-card">
          <div><span className="resource-icon"><Network size={17} /></span><div><strong>Current Rancher Connection</strong><p>{rancherConnection.data?.base_url || "Not configured yet"}</p></div><StatusPill status={rancherConnection.data?.configured ? "connected" : "not_configured"} /></div>
          {rancherConnection.data?.configured && <><dl><div><dt>Configuration source</dt><dd>{rancherConnection.data.source === "environment" ? "ConfigMap / Secret" : "Page-encrypted configuration"}</dd></div><div><dt>TLS Validate</dt><dd>{rancherConnection.data.verify_ssl === false ? "Close" : "On"}</dd></div><div><dt>Discovered clusters</dt><dd>{rancherConnection.data.cluster_count ?? "Read after connecting"}</dd></div><div><dt>Last verified</dt><dd>{timeText(rancherConnection.data.last_checked_at)}</dd></div></dl>{rancherConnection.data.source === "environment" ? <div className="quiet-note"><ShieldCheck size={14} />The current configuration comes from Deployment injected ConfigMap/Secret. Directly replacing the image will not overwrite URL or Token. </div> : <div className="quiet-note"><ShieldCheck size={14} />URL, Token and TLS policy is already encrypted with Fernet Encrypted and saved in the persistent runtime directory.</div>}{rancherConnection.data.editable && <button className="ghost danger" onClick={restoreEnvironmentRancher}><Trash2 size={13} />Delete the page override and restore the ConfigMap</button>}</>}
          {!rancherConnection.data?.configured && <Empty text="Fill in Rancher URL and Token, After verification passes, cluster discovery begins" />}
          {rancherConnection.data?.runtime_error && <div className="inline-error">{rancherConnection.data.runtime_error}</div>}
        </div>
      </div>}
    </section>
    <div className="integration-groups">{groups.map(([id, title, Icon]) => <section className="surface" key={id}><SectionHead icon={Icon} title={title} /><div className="integration-cards">{list(state.data?.items).filter((item: any) => item.category === id).map((item: any) => <div key={item.id}><span className="resource-icon"><CloudCog size={16} /></span><div><strong>{item.name}</strong><p>{item.capability}</p><small>{item.configuration_hint}</small></div><div className="integration-actions"><StatusPill status={item.status} />{id === "collaboration" && item.status === "configured" && <button className="channel-test" onClick={() => testChannel(item.id)} disabled={testing === item.id} title={`Send ${item.name} Test notification`}>{testing === item.id ? <Loader2 className="spin" size={13} /> : <Send size={13} />}</button>}</div></div>)}</div></section>)}</div>
    <section className="surface"><SectionHead icon={GitBranch} title="Cloud resource adapter" meta="Rancher · Generic CSI Storage · Virtualization Platform · Public Cloud" /><div className="capability-grid">{cloudAdapters.length ? cloudAdapters.map((item: any) => <div className="capability-card" key={item.id || item.provider}><span>{item.enabled ? "enabled" : "available"}</span><strong>{item.display_name || item.name || item.provider}</strong><p>{list(item.capabilities).join(" · ") || item.description}</p><small>{item.auth_mode} · {item.inventory_scope}</small></div>) : <Empty text="Via CLOUD_ADAPTERS_JSON to connect Alibaba Cloud, generic CSI storage, virtualization platforms or other cloud adapters" />}</div></section>
    <section className="surface"><SectionHead icon={CheckCircle2} title="Capability coverage" meta="Continuously evolving full-stack intelligent reliability capabilities" /><div className="coverage-table"><div><strong>Capabilities</strong><strong>This system</strong><strong>Description</strong></div>{list(state.data?.coverage).map((item: any) => <div key={item.capability}><span>{item.capability}</span><StatusPill status={item.status} /><small>{item.detail}</small></div>)}</div></section>
  </div>;
}

type AssistantMessage = {
  role: "user" | "assistant";
  text: string;
  at: number;
  page?: string;
  domain?: "app" | "ops";
  sourceCount?: number;
};

const ASSISTANT_OPS_PATTERN = /pod|k8s|kubernetes|fault|Troubleshooting|Cluster|Network|Storage|Alerts|fix|Inspection|Topology|prometheus|cmdb|rancher|namespace|workload|deployment|statefulset/i;

function assistantSuggestions(page: string) {
  if (page.includes("SRE")) return ["How is this diagnosis executed safely?", "Turn the answer into step-by-step operations", "If the fix fails, what is the next step?"];
  if (page.includes("Inspection")) return ["How to view only new risks?", "What risks does production mode check for?", "How to enable human-approved fixes?"];
  if (page.includes("Topology")) return ["How to read the impact scope?", "Explain the critical path and amplification factors", "Kafka/ELK Where can I see the data flow?"];
  if (page.includes("Model")) return ["How do I connect OAuth model?", "How to compare models' ops capabilities?", "How to run shadow evaluations?"];
  if (page.includes("Knowledge")) return ["Runbook How should it be distilled?", "What is the difference between product usage knowledge and ops knowledge?", "How does the assistant use this knowledge?"];
  return ["How do I use this page?", "Recommend my next step", "Where to look first when something breaks?"];
}

function assistantDomain(question: string, page: string): "app" | "ops" {
  return ASSISTANT_OPS_PATTERN.test(`${page}\n${question}`) ? "ops" : "app";
}

export function AssistantDock({ page }: { page: string }) {
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [messages, setMessages] = useState<AssistantMessage[]>(() => {
    try { return JSON.parse(localStorage.getItem("opsforge-unified-assistant") || localStorage.getItem("opsforge-unified-assistant") || "[]"); } catch { return []; }
  });
  const suggestions = useMemo(() => assistantSuggestions(page), [page]);
  const scroller = useRef<HTMLDivElement | null>(null);
  useEffect(() => { localStorage.setItem("opsforge-unified-assistant", JSON.stringify(messages.slice(-40))); requestAnimationFrame(() => { if (scroller.current) scroller.current.scrollTop = scroller.current.scrollHeight; }); }, [messages]);
  useEffect(() => {
    const listener = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") { event.preventDefault(); setOpen(true); }
    };
    window.addEventListener("keydown", listener);
    return () => window.removeEventListener("keydown", listener);
  }, []);
  async function ask(override?: string) {
    const question = (override || input).trim();
    if (!question || loading) return;
    setInput(""); setOpen(true); setLoading(true);
    const domain = assistantDomain(question, page);
    setMessages((current) => [...current, { role: "user", text: question, at: Date.now(), page, domain }]);
    try {
      const data = await apiPost<any>("/api/knowledge/ask", {
        question: `Current page:${page}\nUser question:${question}`,
        domain,
        include_principle: /How it works|Mechanism|Why|principle/i.test(question),
      });
      setMessages((current) => [...current, { role: "assistant", text: data.answer || "No answer found.", at: Date.now(), page, domain, sourceCount: list(data.sources).length }]);
    } catch (error: any) {
      setMessages((current) => [...current, { role: "assistant", text: `Assistant temporarily unavailable:${error.message}`, at: Date.now(), page, domain }]);
    } finally { setLoading(false); }
  }
  return <>
    <button className="assistant-launcher" onClick={() => setOpen(true)} title="Open OpsForge Assistant"><Bot size={19} /><span>Assistant</span><kbd>⌘K</kbd></button>
    <aside className={`assistant-drawer ${open ? "open" : ""}`} aria-hidden={!open}>
      <header>
        <div><span className="assistant-mark"><Bot size={18} /></span><div><strong>OpsForge Assistant</strong><small>Current page:{page}</small></div></div>
        <div className="assistant-header-actions">
          <button onClick={() => setMessages([])} title="Clear conversation"><RefreshCcw size={15} /></button>
          <button onClick={() => setOpen(false)} title="Close"><X size={18} /></button>
        </div>
      </header>
      <div className="assistant-context">
        <span><BrainCircuit size={14} />Knowledge base routing</span>
        <strong>{ASSISTANT_OPS_PATTERN.test(page) ? "Ops Runbook" : "Product usage + Ops RAG"}</strong>
      </div>
      <div className="assistant-suggestions">
        {suggestions.map((item) => <button key={item} onClick={() => ask(item)} disabled={loading}>{item}</button>)}
      </div>
      <div className="assistant-messages" ref={scroller}>
        {messages.length ? messages.map((item, index) => <div className={`assistant-message ${item.role}`} key={`${item.at}-${index}`}>
          <span>{item.role === "assistant" ? "OpsForge" : "You"}{item.page ? ` · ${item.page}` : ""}{item.domain ? ` · ${item.domain === "ops" ? "Ops knowledge" : "Product knowledge"}` : ""}</span>
          <p>{item.text}</p>
          {item.role === "assistant" && typeof item.sourceCount === "number" && <small>{item.sourceCount} knowledge chunks used in this answer</small>}
        </div>) : <div className="assistant-welcome"><BrainCircuit size={24} /><strong>Need help getting started with this system?</strong><p>I combine the current page, the product knowledge base and ops Runbook to suggest the next step.</p></div>}
        {loading && <div className="assistant-thinking"><i /><i /><i />Searching the knowledge base</div>}
      </div>
      <footer>
        <textarea value={input} onChange={(event) => setInput(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); ask(); } }} placeholder="Ask about product usage, ops Runbook or next steps for the current page" />
        <button onClick={() => ask()} disabled={loading || !input.trim()}><Send size={16} /></button>
      </footer>
    </aside>
    {open && <button className="assistant-backdrop" onClick={() => setOpen(false)} aria-label="Close assistant overlay" />}
  </>;
}
