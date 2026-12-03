"use client";

import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { useAgentConsole } from "@/hooks/useAgentConsole";
import { actorId, buildAgentInteractions, logTone, ROLE_LABELS, type InteractionEdge, type InteractionNode } from "@/lib/agent-interactions";
import { formatVietnamTime } from "@/lib/agent-console-utils";
import type { AgentRunDetail, StepNode, TraceEventEnvelope } from "@/lib/agent-console-api";
import s from "./AgentConsoleStudio.module.css";

function Icon({name,size=18}:{name:string;size?:number}) {
  const paths: Record<string,React.ReactNode> = {
    network:<><circle cx="5" cy="12" r="2.5"/><circle cx="18" cy="5" r="2.5"/><circle cx="18" cy="19" r="2.5"/><path d="m7 11 8-5M7 13l8 5"/></>,
    search:<><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 4 4"/></>,
    terminal:<><path d="m5 7 5 5-5 5m8 0h6"/></>,
    refresh:<><path d="M20 7v5h-5M4 17v-5h5"/><path d="M6.1 6.1A8 8 0 0 1 20 12M4 12a8 8 0 0 0 13.9 5.9"/></>,
    pause:<><path d="M8 5v14M16 5v14"/></>,
    play:<path d="m8 4 11 8-11 8Z"/>,
    arrow:<path d="M5 12h14m-6-6 6 6-6 6"/>,
    code:<><path d="m8 7-5 5 5 5m8-10 5 5-5 5m-3-14-2 18"/></>,
    layer:<><path d="m12 3 10 6-10 6L2 9Zm-10 11 10 6 10-6"/></>,
    shield:<><path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6Z"/><path d="m8 12 3 3 5-6"/></>,
    close:<path d="m6 6 12 12M6 18 18 6"/>,
    clock:<><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
    spark:<><path d="m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5Z"/></>,
    expand:<><path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/></>,
    download:<><path d="M12 3v12m-4-4 4 4 4-4M4 16v5h16v-5"/></>,
    activity:<path d="M2 12h5l3-8 4 16 3-8h5"/>,
  };
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]??paths.network}</svg>;
}

const referenceRoles = ["SUPERVISOR","PLANNER","TOOL_EXECUTOR","POLICY_GATEWAY","ACTION_EXECUTOR","VERIFIER"];
const statusLabels:Record<string,string> = {RUNNING:"Đang xử lý",QUEUED:"Chờ worker",VERIFIED:"Đã kiểm chứng",WAITING_APPROVAL:"Chờ duyệt",WAITING_EVIDENCE:"Chờ bằng chứng",UNKNOWN:"Chưa xác minh",BLOCKED:"Bị chặn",FAILED:"Thất bại",CANCELLED:"Đã hủy",STILL_INCONSISTENT:"Còn bất nhất"};
const roleLabel = (id:string) => ROLE_LABELS[id]?.label ?? id;
const time = (value:string) => new Date(value).toLocaleTimeString("vi-VN",{timeZone:"Asia/Ho_Chi_Minh",hour12:false,hour:"2-digit",minute:"2-digit",second:"2-digit"});

const roleColors: Record<string, string> = {SUPERVISOR:"mint",PLANNER:"violet",TOOL_EXECUTOR:"blue",POLICY_GATEWAY:"amber",ACTION_EXECUTOR:"pink",VERIFIER:"mint"};
const roleIcons: Record<string, string> = {SUPERVISOR:"network",PLANNER:"spark",TOOL_EXECUTOR:"terminal",POLICY_GATEWAY:"shield",ACTION_EXECUTOR:"activity",VERIFIER:"shield"};

const shortStepLabels: Record<number, string> = {
  1: "Tín hiệu",
  2: "Lập kế hoạch",
  3: "Đọc dữ liệu",
  4: "Đề xuất",
  5: "Chính sách",
  6: "Thực thi",
  7: "Kiểm chứng",
};

function Network({nodes,edges,selectedRole,selectedEdge,onNode,onEdge,reference,motion,activeEventId,activeRole}:{nodes:InteractionNode[];edges:InteractionEdge[];selectedRole:string;selectedEdge:string|null;onNode:(id:string)=>void;onEdge:(edge:InteractionEdge)=>void;reference:boolean;motion:boolean;activeEventId:string|null;activeRole:string|null}) {
  const scrollRef=useRef<HTMLDivElement>(null);
  const [compact,setCompact]=useState(false);
  useEffect(()=>{
    const element=scrollRef.current;
    if(!element)return;
    const observer=new ResizeObserver(([entry])=>setCompact(entry.contentRect.width<540));
    observer.observe(element);
    return ()=>observer.disconnect();
  },[]);
  const positions = new Map<string,{x:number;y:number}>();
  const rows=Math.ceil(nodes.length/4);
  const compactRows=Math.ceil(nodes.length/2);
  const slots = compact ? nodes.map((_,i)=>[Math.floor(i/2)%2===0?(i%2===0?26:74):(i%2===0?74:26),(Math.floor(i/2)+.5)*100/compactRows]) : nodes.length<=6 ? [[17,25],[50,25],[83,25],[83,75],[50,75],[17,75]] : nodes.map((_,i)=>[15+(i%4)*23,(Math.floor(i/4)+.5)*100/rows]);
  nodes.forEach((n,i)=>positions.set(n.id,{x:slots[i][0],y:slots[i][1]}));
  const height = compact?Math.max(280,compactRows*155):290;
  return <div ref={scrollRef} className={s.networkScroll} data-motion={motion} data-reference={reference} data-compact={compact}><div className={s.networkPlane} style={{height}}>
    <svg className={s.connections} viewBox={`0 0 1000 ${height}`} preserveAspectRatio="none" role="img" aria-label={reference?"Sơ đồ kiến trúc 6 Agent":"Sơ đồ tương tác 6 Agent"}>
      <defs><marker id="console-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 9 5 L 0 9" fill="none" stroke="currentColor" strokeWidth="1.4"/></marker></defs>
      {edges.map((edge,index)=>{
        const a=positions.get(edge.source),b=positions.get(edge.target);
        if(!a||!b)return null;
        const vertical=a.x===b.x;
        const sign=b.x>a.x?1:-1;
        const signY=b.y>a.y?1:-1;
        const x1=a.x*10+(vertical?0:sign*86),x2=b.x*10-(vertical?0:sign*86),y1=a.y*height/100+(vertical?signY*38:0),y2=b.y*height/100-(vertical?signY*38:0);
        const reverse=edges.some(e=>e.source===edge.target&&e.target===edge.source);
        const parallel=edges.filter(e=>e.source===edge.source&&e.target===edge.target).length>1;
        const offset=reverse?sign*22:parallel?(edge.kind==="recorded"?-16:16):0;
        const d=vertical?`M${x1} ${y1} C${x1+offset} ${y1+signY*22},${x2+offset} ${y2-signY*22},${x2} ${y2}`:`M${x1} ${y1} C${x1+sign*54} ${y1+offset},${x2-sign*54} ${y2+offset},${x2} ${y2}`;
        const active = reference || edge.count > 0;
        const highlighted = edge.id === selectedEdge || Boolean(activeEventId && edge.eventIds.includes(activeEventId));
        return <g key={edge.id} data-active={active} data-idle={edge.count===0&&!reference} style={{"--flow-delay":`${index*-.65}s`} as CSSProperties} className={`${s.connection} ${edge.kind==="sequence"||edge.count===0?s.sequence:""} ${highlighted?s.edgeSelected:""}`}>
          <path className={s.connectionTrack} d={d} markerEnd="url(#console-arrow)"/>
          {edge.count>0&&<path className={s.connectionHit} d={d} onClick={()=>onEdge(edge)}/>}
          {active&&motion&&<>
            <path className={s.flowPacket} d={d} pathLength="100"/>
            <circle r="8" fill="#60a5fa" opacity="0.35">
              <animateMotion dur="1.8s" begin={`${(index * 0.45).toFixed(2)}s`} repeatCount="indefinite" path={d}/>
            </circle>
            <circle r="4.2" fill="#1d4ed8" stroke="#ffffff" strokeWidth="1.5">
              <animateMotion dur="1.8s" begin={`${(index * 0.45).toFixed(2)}s`} repeatCount="indefinite" path={d}/>
            </circle>
          </>}
          {edge.count>0&&<text x={(x1+x2)/2+(vertical?16:0)} y={(y1+y2)/2+offset*.75-8} textAnchor="middle">{edge.count}</text>}
        </g>;
      })}
    </svg>
    {nodes.map(node=>{
      const p=positions.get(node.id)!;
      const idle=!reference&&node.count===0;
      return <button type="button" key={node.id} disabled={reference||idle} onClick={()=>onNode(node.id)} aria-label={`Vai trò ${node.label}, ${node.count} sự kiện`} aria-pressed={!reference&&!idle&&selectedRole===node.id}
        data-color={roleColors[node.id]??"blue"} data-active={!reference&&!idle&&node.id===activeRole} data-idle={idle} className={`${s.agentNode} ${reference||idle?s.referenceNode:""} ${node.hasError?s.nodeError:""}`} style={{left:`${p.x}%`,top:`${p.y}%`}}>
        <span className={s.nodeSymbol}><Icon name={roleIcons[node.id]??"network"} size={18}/></span>
        <span className={s.nodeLabel}>{node.label}</span><span className={s.nodeCategory}>{node.category}</span>
        <span className={s.nodeActivity}><span className={s.activityLine}/>{reference?"Sẵn sàng":node.count?`${node.count} sự kiện`:"Chưa kích hoạt"}</span>
        {!reference&&!idle&&<span className={s.nodeDot} data-error={node.hasError}/>}</button>;
    })}
  </div></div>;
}

type DetailTab = "event" | "artifacts" | "json";

function EventDetails({
  event,
  runDetail,
  tab,
  setTab,
  runId,
}: {
  event: TraceEventEnvelope | null;
  runDetail: AgentRunDetail | null;
  tab: DetailTab;
  setTab: (tab: DetailTab) => void;
  runId: string | null;
}) {
  const [copyResult, setCopyResult] = useState("");
  const toolCalls = runDetail?.tool_calls ?? [];
  const evidenceItems = runDetail?.evidence_items ?? [];
  const artifactsCount = toolCalls.length + evidenceItems.length;

  const copy = () => {
    if (event) {
      void navigator.clipboard
        .writeText(JSON.stringify(event, null, 2))
        .then(() => setCopyResult("Đã sao chép"))
        .catch(() => setCopyResult("Không sao chép được"));
    }
  };

  return (
    <aside className={s.inspector} aria-label="Chi tiết sự kiện">
      <div className={s.panelHeading}>
        <span><Icon name="layer" size={16} /> Chi tiết quan sát</span>
        <span className={s.smallLabel}>{event ? `#${event.seq}` : "—"}</span>
      </div>
      <div className={s.tabs} role="tablist" aria-label="Kiểu chi tiết">
        <button type="button" role="tab" aria-selected={tab === "event"} aria-controls="console-event-panel" onClick={() => setTab("event")}>
          Sự kiện
        </button>
        <button type="button" role="tab" aria-selected={tab === "artifacts"} aria-controls="console-event-panel" onClick={() => setTab("artifacts")}>
          Công cụ &amp; Bằng chứng ({artifactsCount})
        </button>
        <button type="button" role="tab" aria-selected={tab === "json"} aria-controls="console-event-panel" onClick={() => setTab("json")}>
          JSON
        </button>
      </div>
      <div className={s.detailBody} id="console-event-panel" role="tabpanel">
        {tab === "artifacts" ? (
          <div className={s.artifactsStack}>
            {runDetail?.proposal && (
              <section className={s.artifactCard}>
                <div className={s.artifactHeader}>
                  <strong>Đề xuất hành động</strong>
                  <span className={s.status} data-tone={logTone(runDetail.proposal.status)}>
                    {runDetail.proposal.status}
                  </span>
                </div>
                <p className={s.artifactMeta}>
                  {runDetail.proposal.action_type} · Rủi ro: {runDetail.proposal.risk_level}
                </p>
                {runDetail.proposal.evidence_refs.length > 0 && (
                  <p className={s.artifactMeta}>
                    Bằng chứng dẫn chiếu: {runDetail.proposal.evidence_refs.join(", ")}
                  </p>
                )}
              </section>
            )}

            <section className={s.artifactGroup}>
              <h3>Công cụ đã gọi ({toolCalls.length})</h3>
              {toolCalls.length === 0 ? (
                <p className={s.artifactEmpty}>Chưa có lệnh gọi công cụ nào trong lượt chạy này.</p>
              ) : (
                toolCalls.map((tc) => (
                  <div key={`${tc.step}-${tc.tool_name}-${tc.timestamp}`} className={s.artifactCard}>
                    <div className={s.artifactHeader}>
                      <code>#{tc.step} · {tc.tool_name}</code>
                      <span className={s.status} data-tone={logTone(tc.status)}>{tc.status}</span>
                    </div>
                    <p className={s.artifactMeta}>{formatVietnamTime(tc.timestamp)}</p>
                  </div>
                ))
              )}
            </section>

            <section className={s.artifactGroup}>
              <h3>Bằng chứng đã thu thập ({evidenceItems.length})</h3>
              {evidenceItems.length === 0 ? (
                <p className={s.artifactEmpty}>Chưa có bản ghi bằng chứng trong lượt chạy này.</p>
              ) : (
                evidenceItems.map((ev) => (
                  <div key={ev.id} className={s.artifactCard}>
                    <div className={s.artifactHeader}>
                      <code>{ev.id}</code>
                      <span className={s.status}>{ev.kind}</span>
                    </div>
                    <p className={s.artifactMeta}>
                      Nguồn: {ev.source} · {ev.source_ref}
                    </p>
                  </div>
                ))
              )}
            </section>
          </div>
        ) : !event ? (
          <div className={s.inspectorEmpty}>
            <div className={s.inspectorOrbit}><i /><i /><span className={s.emptySymbol}><Icon name="code" size={29} /></span></div>
            <span className={s.emptyLabel}>EVENT INSPECTOR</span>
            <h3>Mỗi tương tác,<br />một góc nhìn rõ ràng.</h3>
            <p>Chọn một Agent, đường nối, bước pipeline hoặc dòng nhật ký để khám phá dữ liệu vào, quyết định và kết quả.</p>
            <div className={s.inspectorFeatures}>
              <span><Icon name="terminal" size={15} /> Input &amp; Output</span>
              <span><Icon name="shield" size={15} /> Dữ liệu đã lọc</span>
            </div>
          </div>
        ) : tab === "json" ? (
          <>
            <div className={s.copyBar}>
              <span>Payload đã lọc phía server</span>
              <button type="button" onClick={copy}>{copyResult || "Sao chép JSON"}</button>
            </div>
            <pre className={s.json}>{JSON.stringify(event, null, 2)}</pre>
          </>
        ) : (
          <>
            <div className={s.detailLead}>
              <span className={s.eventType}>{event.component} / {event.actor_role}</span>
              <h2>Sự kiện #{event.seq}: {event.title_vi}</h2>
              <span className={s.status} data-tone={logTone(event.status)}>{event.status}</span>
            </div>
            <dl className={s.properties}>
              <div><dt>Vai trò</dt><dd>{roleLabel(actorId(event.actor_role))}</dd></div>
              <div><dt>Thời điểm</dt><dd>{formatVietnamTime(event.timestamp)}</dd></div>
              <div><dt>Loại sự kiện</dt><dd>{event.kind}</dd></div>
              <div><dt>Run</dt><dd>{runId || event.run_id || "Chưa xác định"}</dd></div>
              {event.tool_name && <div><dt>Công cụ</dt><dd>{event.tool_name}</dd></div>}
            </dl>
            {event.decision_summary && <section className={s.detailSection}><h3>Ghi nhận từ runtime</h3><p>{event.decision_summary}</p></section>}
            {event.error_summary && <section className={`${s.detailSection} ${s.errorDetail}`}><h3>Lỗi được ghi nhận</h3><p>{event.error_summary}</p></section>}
            {event.sanitized_arguments && <section className={s.detailSection}><h3>Input / Tham số công cụ</h3><pre className={s.json}>{JSON.stringify(event.sanitized_arguments, null, 2)}</pre></section>}
            {event.sanitized_result && <section className={s.detailSection}><h3>Output / Kết quả công cụ</h3><pre className={s.json}>{JSON.stringify(event.sanitized_result, null, 2)}</pre></section>}
            <section className={s.detailSection}>
              <h3>Liên kết trace</h3>
              <dl className={s.properties}>
                <div><dt>Event ID</dt><dd>{event.event_id}</dd></div>
                <div><dt>Job</dt><dd>{event.job_id || "Chưa ghi nhận"}</dd></div>
                <div><dt>Span / Parent</dt><dd>{event.span_id || "—"} / {event.parent_span_id || "—"}</dd></div>
              </dl>
            </section>
          </>
        )}
      </div>
      <div className={s.inspectorFoot}><Icon name="shield" size={13} /> Chỉ đọc · Payload được lọc từ nguồn</div>
    </aside>
  );
}

export function AgentConsoleStudio({
  embedded = false,
  onOpenMissionControl,
}: {
  embedded?: boolean;
  onOpenMissionControl?: () => void;
}) {
  const c = useAgentConsole(undefined, embedded ? "mission-control" : undefined);
  const [selection, setSelection] = useState<{ run: string | null; role: string; edge: string | null }>({ run: null, role: "ALL", edge: null });
  const [query, setQuery] = useState("");
  const [mobileView, setMobileView] = useState("map");
  const [detailTab, setDetailTab] = useState<DetailTab>("event");
  const [autoScroll,setAutoScroll]=useState(false);
  const [limit,setLimit]=useState(300);
  const [collapsedMap,setCollapsedMap]=useState(false);
  const [motion,setMotion]=useState(true);
  const logRef=useRef<HTMLDivElement>(null);
  const graph=useMemo(()=>buildAgentInteractions(c.events),[c.events]);
  const currentSelection=selection.run===c.selectedRunId?selection:{run:c.selectedRunId,role:"ALL",edge:null};
  const edge=graph.edges.find(e=>e.id===currentSelection.edge);
  const filtered=useMemo(()=>c.events.filter(event=>{
    if(currentSelection.role!=="ALL"&&actorId(event.actor_role)!==currentSelection.role)return false;
    if(edge&&!edge.eventIds.includes(event.event_id))return false;
    return !query.trim()||`#${event.seq} ${event.title_vi} ${event.kind} ${event.actor_role} ${event.tool_name||""} ${event.decision_summary||""}`.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase());
  }),[c.events,currentSelection.role,edge,query]);
  const visibleLogs=filtered.slice(-limit);
  const selectedEvent=c.events.find(e=>e.event_id===c.selectedEventId)??c.events.at(-1)??null;
  const summary=c.runDetail?.summary;
  const reference = c.events.length === 0 && !c.isReplayMode;
  const nodeMap = new Map(graph.nodes.map((n) => [n.id, n]));
  const extraNodes = graph.nodes.filter((n) => !referenceRoles.includes(n.id));
  const nodes: InteractionNode[] = [
    ...referenceRoles.map((id) => nodeMap.get(id) ?? { id, ...ROLE_LABELS[id], count: 0, eventIds: [], hasError: false }),
    ...extraNodes,
  ];
  const recordedEdgePairs = new Set(graph.edges.map((e) => `${e.source}->${e.target}`));
  const baseEdges: InteractionEdge[] = referenceRoles.slice(1).map((role, i) => ({
    id: `ref-${i}`,
    source: referenceRoles[i],
    target: role,
    kind: "sequence" as const,
    count: 0,
    eventIds: [],
  }));
  const activeEdges = graph.edges;
  const shownEdges: InteractionEdge[] = reference
    ? baseEdges
    : [
        ...activeEdges,
        ...baseEdges.filter((e) => !recordedEdgePairs.has(`${e.source}->${e.target}`)),
      ];
  const latestSeq=c.events.at(-1)?.seq??0;
  useEffect(()=>{if(autoScroll)logRef.current?.scrollTo({top:logRef.current.scrollHeight,behavior:"instant"});},[latestSeq,autoScroll]);
  const focusRole=(role:string)=>{
    setSelection({run:c.selectedRunId,role,edge:null});
    const last=c.events.filter(e=>actorId(e.actor_role)===role).at(-1);
    if(last)c.selectEvent(last.event_id);
  };
  const focusEdge=(item:InteractionEdge)=>{
    setSelection({run:c.selectedRunId,role:"ALL",edge:item.id});
    c.selectEvent(item.eventIds.at(-1)??null);
  };
  const connection=c.isPaused?"Đã tạm dừng xem":c.isReplayMode?"Replay lịch sử":c.isConnected?"Đã kết nối API":"Đang kết nối API";
  const exportLogs=()=>{
    const blob=new Blob([JSON.stringify({schema_version:"finresolve.run-trace/1.0",trace_scope:"SINGLE_RUN",run_id:c.selectedRunId,scope:c.overview?.session_id,world_epoch:c.overview?.world_epoch,summary:c.runDetail?.summary,history_complete:c.events.length===(c.runDetail?.total_events_in_run??-1),events:c.events},null,2)],{type:"application/json"});
    const url=URL.createObjectURL(blob),a=document.createElement("a");a.href=url;a.download=`agent-trace-${(c.selectedRunId||"log").replace(/[^a-z0-9_-]/gi,"_")}.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  };

  return <div className={embedded ? `${s.studio} ${s.studioEmbedded}` : s.studio}>
    {!embedded && (
      <header className={s.appHeader}>
        <a className={s.brand} href={`/agent-console?source=${c.sessionSource}`}>
          <span className={s.brandIcon}><Icon name="network" size={23}/></span>
          <span>Agent Console<small>FINRESOLVE / OBSERVABILITY</small></span>
        </a>
        <div className={s.headerContext}>
          <span className={s.workspaceLabel}>Workspace</span>
          <span className={s.contextSlash}>/</span>
          <span>Agent Console</span>
        </div>
        <div className={s.headerActions}>
          <span className={s.readOnlyBadge}><Icon name="shield" size={14}/> Chỉ đọc</span>
          <span className={s.sourceBadge}>{c.sessionSource === "mission-control" ? "Phiên Mission Control" : "Phiên Guardian"}</span>
        </div>
      </header>
    )}
    <div className={s.body}>
      <aside className={s.sidebar} aria-label="Danh sách lượt chạy">
        <div className={s.sidebarTitle}><span><Icon name="layer" size={16}/> Lượt chạy</span><span className={s.count}>{c.totalRuns}</span></div>
        <label className={s.search}><Icon name="search" size={15}/><input aria-label="Tìm lượt chạy" placeholder="Tìm Run, Job, Case…" value={c.searchTerm} onChange={e=>c.setSearchTerm(e.target.value)}/><kbd>⌕</kbd></label>
        <select className={s.filterSelect} aria-label="Lọc trạng thái lượt chạy" value={c.statusFilter} onChange={e=>c.setStatusFilter(e.target.value)}><option value="ALL">Tất cả trạng thái</option>{Object.entries(statusLabels).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select>
        <div className={s.runList}>{c.runs.length?c.runs.map(run=><button type="button" key={run.run_id} aria-pressed={c.selectedRunId===run.run_id} className={s.runItem} onClick={()=>c.selectRun(run.run_id)}><span className={s.runTop}><span className={s.runDot} data-tone={logTone(run.status)}/><span>{run.run_id}</span><span className={s.runChevron}>›</span></span><span className={s.runName}>{run.trigger_summary_vi}</span><span className={s.runMeta}><span>{statusLabels[run.status]||run.status_label_vi}</span><span>{run.events_count} events</span></span><span className={s.runTime}>{formatVietnamTime(run.started_at||run.created_at)}</span></button>):<div className={s.emptyRuns}><Icon name="clock" size={23}/><strong>{c.loading?"Đang tải lượt chạy…":"Chưa có lượt chạy"}</strong><span>Log mới sẽ xuất hiện tại đây khi phiên có hoạt động.</span></div>}</div>
        <div className={s.pagination}><button type="button" aria-label="Trang trước" disabled={c.page<=1} onClick={()=>c.setPage(c.page-1)}>←</button><span>Trang {c.page}</span><button type="button" aria-label="Trang sau" disabled={!c.hasMoreRuns} onClick={()=>c.setPage(c.page+1)}>→</button></div>
        <div className={s.sessionCard}><span className={s.sessionLabel}><span className={s.onlineDot} data-live={c.isConnected}/> Phiên quan sát</span><code>{c.overview?.session_id||"Đang khởi tạo…"}</code><span>Epoch {c.overview?.world_epoch??"—"} <b>·</b> Chỉ đọc</span></div>
      </aside>

      <section className={s.workspace}>
        <div className={s.workspaceHeading}>
          <div className={s.headingLeft}>
            <h1>Agent Console<span className={s.titleDot}>.</span></h1>
            <code className={s.runChip}>{c.selectedRunId || "Chưa chọn lượt chạy"}</code>
            {summary && !c.isReplayMode && (
              <span className={s.status} data-tone={logTone(summary.status)}>
                {statusLabels[summary.status] || summary.status_label_vi}
              </span>
            )}
          </div>
          <div className={s.toolbar}>
            <span className={s.miniStat}><b>{c.totalRuns}</b> lượt</span>
            <span className={s.miniStat}><b>{graph.nodes.length}/6</b> Agent</span>
            <span className={s.miniStat}><b>{c.events.length}</b> sự kiện</span>
            <button type="button" className={s.toolButton} aria-label={c.isPaused ? "Tiếp tục cập nhật" : "Tạm dừng cập nhật"} onClick={c.togglePause}>
              <Icon name={c.isPaused ? "play" : "pause"} size={15} />
              <span>{c.isPaused ? "Tiếp tục" : "Tạm dừng"}</span>
            </button>
            <button type="button" className={`${s.toolButton} ${c.isReplayMode ? s.activeTool : ""}`} aria-label={c.isReplayMode ? "Thoát Replay" : "Replay"} disabled={!c.totalReplaySteps} onClick={c.isReplayMode ? c.exitReplay : c.enterReplay}>
              <Icon name="clock" size={15} />
              <span>{c.isReplayMode ? "Thoát Replay" : "Replay"}</span>
            </button>
            <button type="button" className={s.toolButton} aria-label="Làm mới log" title="Làm mới log" onClick={c.refreshNow} disabled={c.isReplayMode}>
              <Icon name="refresh" size={15} />
            </button>
            <button type="button" className={s.exportButton} onClick={exportLogs} disabled={!c.events.length || c.isReplayMode}>
              <Icon name="download" size={15} /> Xuất log
            </button>
          </div>
        </div>

        {!c.loading && !c.totalRuns && !c.searchTerm && c.statusFilter === "ALL" && (
          <div className={s.ctaBanner}>
            <div>
              <strong>Chưa có lượt chạy nào trong nguồn {c.sessionSource === "mission-control" ? "Mission Control" : "Guardian"}</strong>
              <p>Chạy một kịch bản bên Mission Control để xem luồng 6 Agent hoạt động trực tiếp.</p>
            </div>
            {onOpenMissionControl ? (
              <button type="button" className={s.ctaButton} onClick={onOpenMissionControl}>
                Chạy kịch bản ngay <Icon name="arrow" size={14} />
              </button>
            ) : (
              <a href="/demo?tab=mission-control" className={s.ctaButton}>
                Mở Mission Control <Icon name="arrow" size={14} />
              </a>
            )}
          </div>
        )}

        {(c.runDetail?.flow_steps?.length ?? 0) > 0 && (
          <section className={s.pipelineStrip} aria-label="Tiến trình thực thi Agent">
            {(c.runDetail?.flow_steps ?? []).map((step: StepNode) => (
              <button
                key={step.id}
                type="button"
                data-tone={logTone(step.status)}
                data-halt={step.is_current_halt}
                data-empty={step.event_ids.length === 0}
                className={s.pipelineStep}
                title={`${step.title_vi} — ${step.status_label_vi} (${step.event_ids.length} sự kiện)`}
                onClick={() => {
                  const lastEvId = step.event_ids.at(-1);
                  if (lastEvId) {
                    c.selectEvent(lastEvId);
                    setDetailTab("event");
                  }
                }}
              >
                <span className={s.stepIndex}>{step.step_index}</span>
                <span className={s.stepTitle}>{shortStepLabels[step.step_index] ?? step.title_vi}</span>
                {step.event_ids.length > 0 && <span className={s.stepCount}>{step.event_ids.length}</span>}
              </button>
            ))}
          </section>
        )}

        <div className={s.mobilePicker}><select aria-label="Chọn lượt chạy" value={c.selectedRunId??""} onChange={e=>c.selectRun(e.target.value)}><option value="">Chọn lượt chạy</option>{c.runs.map(r=><option key={r.run_id} value={r.run_id}>{r.run_id}</option>)}</select></div>
        {c.error&&<div className={s.errorBanner} role="alert">{c.error} <button type="button" onClick={c.refreshNow}>Thử kết nối lại</button></div>}
        <div className={s.mobileTabs} role="tablist" aria-label="Vùng làm việc">{[["map","Bản đồ Agent"],["logs","Nhật ký"],["detail","Chi tiết"]].map(([id,label])=><button key={id} type="button" role="tab" aria-selected={mobileView===id} onClick={()=>setMobileView(id)}>{label}</button>)}</div>

        <div className={s.workbench} data-view={mobileView} data-reference={reference}>
          <div className={s.center} data-map-collapsed={collapsedMap} data-reference={reference}>
            <section className={s.networkPanel} aria-label="Bản đồ tương tác Agent">
              <div className={s.panelHeading}>
                <span><span className={s.headingIcon}><Icon name="network" size={16}/></span> Bản đồ 6 Agent <span className={s.panelCount}>{graph.nodes.length}/6 hoạt động</span></span>
                <div className={s.graphHeadingActions}>
                  <button type="button" className={s.motionButton} aria-pressed={motion} onClick={()=>setMotion(v=>!v)}>
                    <Icon name={motion?"pause":"play"} size={12}/>{motion?"Dừng hiệu ứng":"Chạy hiệu ứng"}
                  </button>
                  <button type="button" aria-label={collapsedMap?"Hiện bản đồ":"Thu gọn bản đồ"} onClick={()=>setCollapsedMap(v=>!v)}>
                    <Icon name={collapsedMap?"expand":"close"} size={14}/>
                  </button>
                </div>
              </div>
              {!collapsedMap&&<Network nodes={nodes} edges={shownEdges} reference={reference} motion={motion&&!c.isPaused&&(!c.isReplayMode||c.isReplayPlaying)} activeEventId={selectedEvent?.event_id??null} activeRole={selectedEvent?actorId(selectedEvent.actor_role):null} selectedRole={currentSelection.role} selectedEdge={currentSelection.edge} onNode={focusRole} onEdge={focusEdge}/>}
            </section>

            <section className={s.logPanel} aria-label="Nhật ký sự kiện">
              <div className={s.logHeaderBar}>
                <span className={s.logTitle}>
                  <Icon name="terminal" size={16}/> Nhật ký thực thi
                  <span className={s.panelCount}>{filtered.length}/{c.events.length}</span>
                </span>
                <div className={s.logInlineControls}>
                  <label className={s.search}>
                    <Icon name="search" size={13}/>
                    <input placeholder="Tìm sự kiện..." aria-label="Lọc sự kiện" value={query} onChange={e=>setQuery(e.target.value)}/>
                  </label>
                  <select aria-label="Lọc vai trò" className={s.filterSelect} value={currentSelection.role} onChange={e=>focusRole(e.target.value)}>
                    <option value="ALL">Tất cả vai trò</option>
                    {graph.nodes.map(n=><option key={n.id} value={n.id}>{n.label}</option>)}
                  </select>
                  {edge&&<button className={s.clearFilter} type="button" onClick={()=>setSelection({run:c.selectedRunId,role:"ALL",edge:null})}>Bỏ lọc <Icon name="close" size={11}/></button>}
                  <label className={s.check}><input type="checkbox" checked={autoScroll} onChange={e=>setAutoScroll(e.target.checked)}/> Bám cuối</label>
                </div>
              </div>
              <div className={s.logColumns}><span>THỜI GIAN</span><span>AGENT</span><span>DIỄN BIẾN &amp; CÔNG CỤ</span><span>TRẠNG THÁI</span></div>
              <div className={s.logStream} ref={logRef}>{filtered.length>limit&&<button className={s.olderLogs} type="button" onClick={()=>setLimit(n=>n+300)}>Hiện thêm log cũ · {filtered.length-limit} sự kiện</button>}{visibleLogs.length?visibleLogs.map(event=><button type="button" key={event.event_id} className={s.logRow} aria-pressed={selectedEvent?.event_id===event.event_id} onClick={()=>{c.selectEvent(event.event_id);setDetailTab("event");}}><span className={s.logTime}>{time(event.timestamp)}<small>#{event.seq}</small></span><span className={s.logActor}>{roleLabel(actorId(event.actor_role))}</span><span className={s.logMessage}><strong>{event.title_vi}</strong><span>{event.decision_summary||event.tool_name||event.kind}</span></span><span className={s.logResult} data-tone={logTone(event.status)}>{event.status}</span></button>):<div className={s.emptyLog}><Icon name="terminal" size={25}/><h3>{c.events.length?"Không có log khớp bộ lọc":"Chưa có sự kiện trong phiên này"}</h3><p>{c.events.length?"Thử đổi vai trò hoặc từ khóa để xem các sự kiện khác.":"Chạy một kịch bản trong Mission Control để Console ghi nhận toàn bộ luồng Agent."}</p>{!c.events.length&&(onOpenMissionControl?<button type="button" className={s.ctaButton} onClick={onOpenMissionControl}>Chuyển sang Mission Control <Icon name="arrow" size={14}/></button>:<a href="/demo?tab=mission-control">Mở Mission Control <Icon name="arrow" size={14}/></a>)}</div>}</div>
            </section>
          </div>
          <EventDetails event={selectedEvent} runDetail={c.runDetail} tab={detailTab} setTab={setDetailTab} runId={c.selectedRunId}/>
        </div>

        {c.isReplayMode&&<div className={s.replayBar} aria-label="Replay chỉ đọc"><span><Icon name="clock" size={16}/> Replay chỉ đọc · Snapshot cuối được ẩn</span><button type="button" onClick={c.stepReplayBackward} aria-label="Sự kiện trước">‹</button><button type="button" onClick={c.toggleReplayPlay} aria-label={c.isReplayPlaying?"Dừng phát":"Phát lịch sử"}><Icon name={c.isReplayPlaying?"pause":"play"} size={14}/></button><button type="button" onClick={c.stepReplayForward} aria-label="Sự kiện tiếp">›</button><input aria-label="Mốc replay" type="range" min={0} max={c.totalReplaySteps} value={c.replayStep} onChange={e=>c.setReplayStep(Number(e.target.value))}/><code>{c.replayStep}/{c.totalReplaySteps}</code><button type="button" onClick={c.exitReplay} aria-label="Thoát replay"><Icon name="close" size={14}/></button></div>}
      </section>
    </div>
    <footer className={s.statusBar}><span><span className={s.onlineDot} data-live={c.isConnected&&!c.isPaused}/>{connection}</span><span>{summary?.model_mode||"Chưa có mode thực thi"} <b>·</b> {c.events.length} sự kiện đã tải <b>·</b> {summary?.trace_completeness==="COMPLETE"?"Trace đầy đủ":"Trace một phần / chưa ghi nhận"}</span><span>Quan sát độc lập <Icon name="shield" size={12}/></span></footer>
  </div>;
}
