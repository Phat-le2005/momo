import assert from "node:assert/strict";
import test from "node:test";
import { buildAgentInteractions } from "./agent-interactions.ts";
import type { TraceEventEnvelope } from "./agent-console-api";

const ev = (id:string,seq:number,role:string,extra:Partial<TraceEventEnvelope>={}) => ({event_id:id,seq,actor_role:role,kind:"TOOL_READ_COMPLETED",status:"OK",metadata:{},...extra}) as TraceEventEnvelope;

test("empty trace has no fabricated Agent activity",()=>{
  assert.deepEqual(buildAgentInteractions([]),{nodes:[],edges:[]});
});
test("adjacent roles create sequence edges, never fabricated messages",()=>{
  const g=buildAgentInteractions([ev("a",1,"PLANNER"),ev("b",2,"TOOL_EXECUTOR"),ev("c",3,"PLANNER")]);
  assert.equal(g.nodes.length,2);
  assert.ok(g.edges.every(e=>e.kind==="sequence"));
  assert.equal(g.nodes.find(n=>n.id==="PLANNER")?.count,2);
});
test("explicit handoff creates only its recorded source and recipient",()=>{
  const g=buildAgentInteractions([ev("a",1,"SUPERVISOR",{kind:"AGENT_HANDOFF",metadata:{from_role:"FINANCE",to_role:"OPERATIONS"}})]);
  assert.equal(g.edges[0].kind,"recorded");
  assert.equal(g.edges[0].source,"FINANCE");
  assert.equal(g.edges[0].target,"OPERATIONS");
  assert.equal(g.nodes.find(n=>n.id==="FINANCE")?.count,0);
  assert.deepEqual(g.edges[0].eventIds,["a"]);
});
test("a real parent span records a relation; missing parent does not",()=>{
  const g=buildAgentInteractions([ev("a",1,"PLANNER",{span_id:"s1"}),ev("b",2,"TOOL_EXECUTOR",{parent_span_id:"s1"})]);
  assert.equal(g.edges[0].kind,"recorded");
  assert.deepEqual(g.edges[0].eventIds,["a","b"]);
});
test("late timestamps do not redefine sequence and free-form metadata does not imply handoff",()=>{
  const g=buildAgentInteractions([ev("b",2,"TOOL_EXECUTOR",{timestamp:"2000-01-01",metadata:{from_role:"RISK",to_role:"FINANCE"}}),ev("a",1,"PLANNER")]);
  assert.equal(g.edges[0].source,"PLANNER");
  assert.equal(g.edges[0].kind,"sequence");
  assert.equal(g.nodes.some(n=>n.id==="RISK"),false);
});
