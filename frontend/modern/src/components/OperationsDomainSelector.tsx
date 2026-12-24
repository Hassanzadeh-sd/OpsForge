import {
  Boxes,
  CloudCog,
  Database,
  HardDrive,
  Layers3,
  ServerCog,
} from "lucide-react";
import { useAsync } from "../hooks/useAsync";
import { apiGet, asList } from "../lib/api";

export type OperationsDomainId =
  | ""
  | "kubernetes"
  | "database"
  | "virtual_machine"
  | "storage"
  | "middleware"
  | "cloud_service";

type Domain = {
  id: Exclude<OperationsDomainId, "">;
  name: string;
  short_name: string;
  description: string;
  target_label: string;
  status: string;
  resource_count?: number | null;
};

const FALLBACK_DOMAINS: Domain[] = [
  { id: "kubernetes", name: "Kubernetes", short_name: "K8s", description: "Cluster, Workload, Pod, network, config, and PV/PVC risks.", target_label: "Cluster / Namespace / Workload", status: "ready" },
  { id: "database", name: "Database", short_name: "DB", description: "Instances, connections, SQL, locks, replication, capacity, and backup risks.", target_label: "Database instance / Cluster", status: "adapter_ready" },
  { id: "virtual_machine", name: "Virtual machine / Host", short_name: "VM", description: "OS, services, disks, network, processes, and security baseline risks.", target_label: "Host / Virtual machine", status: "adapter_ready" },
  { id: "storage", name: "Enterprise storage", short_name: "Storage", description: "Storage pools, volumes, paths, ACL, snapshots, capacity, and latency risks.", target_label: "Storage system / Storage pool / Volume", status: "adapter_ready" },
  { id: "middleware", name: "Middleware", short_name: "Middleware", description: "Messaging, cache, registry config, and log middleware risks.", target_label: "Middleware cluster / Instances", status: "adapter_ready" },
  { id: "cloud_service", name: "Cloud resources", short_name: "Cloud", description: "Compute, network, load balancing, quotas, and managed service risks.", target_label: "Account / Region / Cloud resources", status: "adapter_ready" },
];

function DomainIcon({ id, size = 20 }: { id: string; size?: number }) {
  if (id === "kubernetes") return <Boxes size={size} />;
  if (id === "database") return <Database size={size} />;
  if (id === "virtual_machine") return <ServerCog size={size} />;
  if (id === "storage") return <HardDrive size={size} />;
  if (id === "middleware") return <Layers3 size={size} />;
  return <CloudCog size={size} />;
}

export function OperationsDomainSelector({
  value,
  onChange,
  compact = false,
  mode = "operate",
}: {
  value: OperationsDomainId;
  onChange: (value: OperationsDomainId) => void;
  compact?: boolean;
  mode?: "operate" | "inspect";
}) {
  const [catalog] = useAsync<any>(() => apiGet("/api/operations/domains").catch(() => ({ domains: FALLBACK_DOMAINS })), []);
  const domains = (asList(catalog.data?.domains).length ? asList(catalog.data?.domains) : FALLBACK_DOMAINS) as Domain[];
  const selected = domains.find((item) => item.id === value);

  if (compact && selected) {
    return <div className="domain-selector compact">
      <span className="domain-selector-icon"><DomainIcon id={selected.id} size={17} /></span>
      <div><small>Current ops domain</small><strong>{selected.name}</strong></div>
      <select value={value} onChange={(event) => onChange(event.target.value as OperationsDomainId)} aria-label="Switch operations domain">
        {domains.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select>
      <p>{selected.target_label} · {mode === "inspect" ? "Inspection, root cause, Skill, approval and verification" : "Risk diagnosis, plans, approval and verification"}</p>
    </div>;
  }

  return <section className="domain-gate">
    <nav className="domain-gate-grid" aria-label="Infrastructure ops entry">
      {domains.map((item) => <button key={item.id} onClick={() => onChange(item.id)} aria-label={`Enter ${item.name}`}>
        <span className="domain-card-icon"><DomainIcon id={item.id} size={27} /></span>
        <div><strong>{item.name}</strong><small>{item.short_name}</small></div>
        <span className="domain-card-enter" aria-hidden="true">→</span>
      </button>)}
    </nav>
  </section>;
}
