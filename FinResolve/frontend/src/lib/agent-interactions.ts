import type { TraceEventEnvelope } from "./agent-console-api";

export type InteractionNode = { id: string; label: string; category: string; count: number; eventIds: string[]; hasError: boolean };
export type InteractionEdge = { id: string; source: string; target: string; kind: "recorded" | "sequence"; count: number; eventIds: string[] };

export const ROLE_LABELS: Record<string, {label:string;category:string}> = {
  SUPERVISOR:{label:"Supervisor",category:"ĐIỀU PHỐI"},
  PLANNER:{label:"AI Planner",category:"LẬP KẾ HOẠCH"},
  TOOL_EXECUTOR:{label:"Tool Gateway",category:"CÔNG CỤ ĐỌC"},
  POLICY_GATEWAY:{label:"Policy Engine",category:"KIỂM SOÁT"},
  ACTION_EXECUTOR:{label:"Action Executor",category:"THỰC THI"},
  VERIFIER:{label:"Verifier",category:"KIỂM CHỨNG"},
  MONITOR:{label:"Monitor",category:"QUAN SÁT"},
  FINANCE:{label:"Finance Agent",category:"TÀI CHÍNH"},
  OPERATIONS:{label:"Operations Agent",category:"VẬN HÀNH"},
  RISK:{label:"Risk Agent",category:"RỦI RO"},
  SUPPORT:{label:"Support Agent",category:"HỖ TRỢ"},
  SYSTEM:{label:"System",category:"HỆ THỐNG"},
};

export function actorId(role: string | null | undefined): string {
  return role?.trim().toUpperCase() || "SYSTEM";
}

/** Sequence edges mean observed log order, never causal messages or parallel execution. */
export function buildAgentInteractions(input: TraceEventEnvelope[]) {
  const events = [...input].sort((a,b)=>a.seq-b.seq || a.event_id.localeCompare(b.event_id));
  const nodes = new Map<string, InteractionNode>();
  const edges = new Map<string, InteractionEdge>();
  const bySpan = new Map(events.filter(e=>e.span_id).map(e=>[e.span_id!,e]));
  const ensure = (role:string) => {
    const id = actorId(role);
    if (!nodes.has(id)) {
      const meta = ROLE_LABELS[id] ?? {label:id,category:"VAI TRÒ ĐƯỢC GHI"};
      nodes.set(id,{id,...meta,count:0,eventIds:[],hasError:false});
    }
    return nodes.get(id)!;
  };
  const link = (from:string,to:string,kind:InteractionEdge["kind"],ids:string[]) => {
    const source = ensure(from).id, target = ensure(to).id;
    if (source===target) return;
    const id = `${kind}:${source}:${target}`;
    const edge = edges.get(id) ?? {id,source,target,kind,count:0,eventIds:[]};
    edge.count++;
    edge.eventIds = [...new Set([...edge.eventIds,...ids])];
    edges.set(id,edge);
  };
  let previous: TraceEventEnvelope | undefined;
  for (const event of events) {
    const node = ensure(event.actor_role);
    node.count++; node.eventIds.push(event.event_id);
    node.hasError ||= /FAILED|ERROR|TIMEOUT|INCONSISTENT/.test(`${event.status} ${event.kind}`);
    const parent = event.parent_span_id ? bySpan.get(event.parent_span_id) : undefined;
    const meta = event.metadata ?? {};
    const handoff = /HANDOFF|MESSAGE|TASK_ASSIGN/.test(event.kind);
    const from = meta.from_role ?? meta.sender_role ?? meta.from_agent;
    const to = meta.to_role ?? meta.recipient_role ?? meta.to_agent;
    if (handoff && typeof from==="string" && typeof to==="string" && from.trim() && to.trim()) {
      link(from,to,"recorded",[event.event_id]);
    } else if (parent) {
      link(parent.actor_role,event.actor_role,"recorded",[parent.event_id,event.event_id]);
    } else if (previous) {
      link(previous.actor_role,event.actor_role,"sequence",[previous.event_id,event.event_id]);
    }
    previous = event;
  }
  return {nodes:[...nodes.values()],edges:[...edges.values()]};
}

export function logTone(status:string): "good" | "warn" | "bad" | "neutral" {
  if (/FAILED|ERROR|REJECTED|BLOCKED/.test(status)) return "bad";
  if (/UNKNOWN|TIMEOUT|INCONSISTENT|WAITING/.test(status)) return "warn";
  if (/^(OK|PASSED|VERIFIED|SUCCEEDED|EXECUTED)$/.test(status)) return "good";
  return "neutral";
}
