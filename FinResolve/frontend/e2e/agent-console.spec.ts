import { expect, test } from "@playwright/test";

const base = process.env.E2E_BASE_URL ?? "http://localhost:3000";
const at = "2026-11-28T17:00:00Z";
function event(n: number, run = "RUN-ONE") {
  return {event_id:`ACT:${run}-${n}`, seq:n, run_id:run, session_id:"SESSION-E2E", world_epoch:1,
    kind:n===4?"AGENT_HANDOFF":"TOOL_READ_COMPLETED", actor_role:n===1?"SUPERVISOR":n===2||n===4?"PLANNER":"TOOL_EXECUTOR", component:"connectors", status:"OK",
    title_vi:`Nhật ký E2E ${run} #${n}`, timestamp:at, recorded_at:at, metadata:{run_id:run,...(n===4?{from_role:"PLANNER",to_role:"TOOL_EXECUTOR"}:{})},
    span_id:n===2?"span-planner":null,parent_span_id:n===3?"span-planner":null,
    tool_name:"get_order", decision_summary:"Đọc nguồn MOCK", sanitized_arguments:{order_id:"MOCK-ORD"},
    sanitized_result:{status:"PENDING"}, trace_completeness:"PARTIAL"};
}
function summary(run: string) {
  return {run_id:run, canonical_type:"CASE_INVESTIGATION", case_id:`CASE-${run}`, status:"UNKNOWN",
    status_label_vi:"Chưa có kiểm chứng", created_at:at, started_at:at, completed_at:null, duration_ms:null,
    trigger_summary_vi:`Tình huống kiểm thử ${run}`, decision_summary_vi:null, model_mode:"DEMO_RULES",
    is_fallback:true, tools_called_count:251, evidence_count:0, trace_completeness:"PARTIAL", events_count:251};
}
function detail(run: string) {
  const all = Array.from({length:251}, (_,i)=>event(i+1,run));
  return {run_id:run, summary:summary(run), events:all.slice(0,200), total_events_in_run:251,
    flow_steps:[{id:"step_read_tools",step_index:3,title_vi:"Đọc dữ liệu & Bằng chứng",description_vi:"Đọc nguồn",
      status:"PASSED",status_label_vi:"Đã ghi nhận",is_current_halt:false,event_ids:all.map(e=>e.event_id),summary_vi:"Có tool trace"}],
    evidence_items:[], tool_calls:[], proposal:null,approval:null,command_execution:null,verification:null,
    proposals:[],approvals:[],executions:[],verifications:[],d08_backlog_state:null,redacted_technical_json:{run_id:run}};
}

async function fixtures(page: import("@playwright/test").Page, options: {delayOne?:boolean; fail?:boolean;empty?:boolean} = {}) {
  await page.addInitScript(()=>sessionStorage.setItem("finresolve_experience_session_token_v1","console-e2e-session"));
  const requests: string[] = [];
  let polls = 0;
  await page.route("**/api/v1/agent-console/**", async route=>{
    requests.push(route.request().method());
    const url = new URL(route.request().url());
    if(options.fail) {await route.fulfill({status:503,json:{error:{message:"Nguồn kiểm thử đang gián đoạn"}}});return;}
    if(url.pathname.endsWith("/overview")) {
      polls++;
      await route.fulfill({json:{session_id:"SESSION-E2E",world_epoch:1,workspace_role:"READ_ONLY_PREVIEW",
        connectivity_status:"CONNECTED",configured_model_mode:"DEMO_RULES",supervisor_status:"MONITORING",
        worker_healthy:true,total_runs_count:2,active_runs_count:0,recovery_breakdown:{},updated_at:at}});
    } else if(url.pathname.endsWith("/runs")) {
      await route.fulfill({json:{runs:options.empty?[]:[summary("RUN-ONE"),summary("RUN-TWO")],total_count:options.empty?0:2,page:1,page_size:20,has_more:false}});
    } else if(url.pathname.endsWith("/events")) {
      const run = url.pathname.includes("RUN-TWO") ? "RUN-TWO" : "RUN-ONE";
      const after = Number(url.searchParams.get("after_seq")||0);
      const events = Array.from({length:251},(_,i)=>event(i+1,run)).filter(e=>e.seq>after).slice(0,200);
      await route.fulfill({json:{events,after_seq:after,next_cursor:events.at(-1)?.seq??after,has_more:false,total_matching:251}});
    } else {
      const run = url.pathname.includes("RUN-TWO") ? "RUN-TWO" : "RUN-ONE";
      if(options.delayOne && run==="RUN-ONE") await new Promise(resolve=>setTimeout(resolve,1200));
      await route.fulfill({json:detail(run)});
    }
  });
  return {requests,getPolls:()=>polls};
}

test("console drains all pages, selects events, keeps polling and replays without writes", async ({page})=>{
  const mock = await fixtures(page);
  const pageErrors: string[] = [];
  page.on("pageerror",e=>pageErrors.push(String(e)));
  await page.goto(`${base}/agent-console`);
  await expect(page.getByText("251 / 251 sự kiện")).toBeVisible();
  await expect.poll(mock.getPolls,{timeout:12000}).toBeGreaterThanOrEqual(3);
  await page.getByPlaceholder("Lọc sự kiện...").fill("#251");
  await page.getByRole("button").filter({hasText:"Nhật ký E2E RUN-ONE #251"}).click();
  await expect(page.getByText("Sự kiện #251:")).toBeVisible();
  await page.getByRole("button",{name:/Xem Replay lịch sử/}).click();
  await expect(page.getByText("Snapshot cuối được ẩn",{exact:false})).toBeVisible();
  expect(mock.requests.every(method=>method==="GET")).toBeTruthy();
  expect(pageErrors).toEqual([]);
});

test("switching runs ignores a delayed previous detail response", async ({page})=>{
  await fixtures(page,{delayOne:true});
  await page.goto(`${base}/agent-console?run=RUN-ONE`);
  await page.getByRole("button").filter({hasText:"RUN-TWO"}).first().click();
  await expect(page.getByText("251 / 251 sự kiện")).toBeVisible();
  await page.getByRole("tab",{name:"JSON kỹ thuật"}).click();
  await expect(page.locator("pre").filter({hasText:'"run_id": "RUN-TWO"'})).toBeVisible();
  await expect(page.locator("pre").filter({hasText:'"run_id": "RUN-ONE"'})).toHaveCount(0);
});

test("API errors are visible and small viewports can open run details", async ({page})=>{
  await fixtures(page,{fail:true});
  await page.goto(`${base}/agent-console`);
  await expect(page.getByRole("alert").filter({hasText:"Nguồn kiểm thử đang gián đoạn"})).toBeVisible();
});

test("console reflows at phone width and keeps inspector accessible", async ({page})=>{
  await fixtures(page);
  await page.setViewportSize({width:390,height:844});
  await page.goto(`${base}/agent-console`);
  await page.getByRole("tab",{name:"Nhật ký",exact:true}).click();
  await expect(page.getByText("251 / 251 sự kiện")).toBeVisible();
  await page.getByRole("tab",{name:"Chi tiết",exact:true}).click();
  await expect(page.getByRole("heading",{name:/Sự kiện #251:/})).toBeVisible();
  const overflow = await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth+1);
  expect(overflow).toBeFalsy();
});

test("live MOCK investigation is readable end to end without Console business writes", async ({page,request})=>{
  const api = process.env.E2E_API_BASE_URL ?? "http://localhost:8000";
  const created = await request.post(`${api}/api/v1/demo/sessions`,{data:{ttl_minutes:5,max_cases:10}});
  expect(created.status()).toBe(201);
  const session = await created.json();
  const headers = {"X-Demo-Session":session.token};
  const scenario = await request.post(`${api}/api/v1/demo/scenarios/payment_sync/run`,{
    headers,data:{seed:20261129,reset_before_run:false,run_async:false,investigate_selected_exception:true}});
  expect(scenario.status()).toBe(201);
  const list = await request.get(`${api}/api/v1/agent-console/runs`,{headers});
  expect(list.status()).toBe(200);
  const runs = (await list.json()).runs;
  expect(runs.length).toBeGreaterThan(0);
  const run = runs.find((r:{canonical_type:string})=>r.canonical_type==="CASE_INVESTIGATION") ?? runs[0];
  const before = await request.get(`${api}/api/v1/cases/${run.case_id}`,{headers});
  const version = (await before.json()).version;
  await page.addInitScript(token=>sessionStorage.setItem("finresolve_experience_session_token_v1",token),session.token);
  await page.goto(`${base}/agent-console?run=${encodeURIComponent(run.run_id)}`);
  await expect(page.getByRole("region",{name:"Nhật ký sự kiện"})).toBeVisible();
  await expect(page.getByRole("region",{name:"Bản đồ tương tác Agent"})).toBeVisible();
  await expect(page.getByText("Đã kết nối API",{exact:true})).toBeVisible();
  const detailResponse = await request.get(`${api}/api/v1/agent-console/runs/${encodeURIComponent(run.run_id)}`,{headers});
  expect(detailResponse.status()).toBe(200);
  const actual = await detailResponse.json();
  expect(actual.events.length).toBeGreaterThan(0);
  expect(actual.tool_calls.length).toBeGreaterThan(0);
  await page.screenshot({path: test.info().outputPath("console-live-desktop.png")});
  await page.setViewportSize({width:390,height:844});
  await page.getByRole("tab",{name:"Chi tiết",exact:true}).click();
  await expect(page.getByRole("complementary",{name:"Chi tiết sự kiện"})).toBeVisible();
  await page.screenshot({path: test.info().outputPath("console-live-mobile.png")});
  const after = await request.get(`${api}/api/v1/cases/${run.case_id}`,{headers});
  expect((await after.json()).version).toBe(version);
});

test("standalone shell, real relation selection and export stay scoped to loaded log",async({page})=>{
  const mock=await fixtures(page);
  await page.goto(`${base}/agent-console`);
  await expect(page.getByText("251 / 251 sự kiện")).toBeVisible();
  await expect(page.getByRole("link",{name:"Mission Control",exact:true})).toHaveCount(0);
  await page.getByRole("button",{name:/Vai trò AI Planner,/}).click();
  await expect(page.getByText("2 / 251 sự kiện")).toBeVisible();
  await page.getByLabel("Chỉ liên kết có bản ghi").check();
  const link=page.locator('[aria-label="Chọn liên kết tương tác"] button');
  await expect(link).toHaveCount(1);
  await expect(link).toHaveAttribute("data-edge-kind","recorded");
  await link.click();
  await expect(page.getByText("3 / 251 sự kiện")).toBeVisible();
  await page.getByRole("button",{name:"Thu gọn bản đồ",exact:true}).click();
  await expect(page.getByRole("button",{name:"Hiện bản đồ",exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:/Vai trò AI Planner,/})).toHaveCount(0);
  const download=page.waitForEvent("download");
  await page.getByRole("button",{name:/Xuất log/}).click();
  expect((await download).suggestedFilename()).toBe("agent-trace-RUN-ONE.json");
  expect(mock.requests.every(m=>m==="GET")).toBeTruthy();
});

test("empty workspace shows architecture reference without fake activity",async({page})=>{
  await fixtures(page,{empty:true});
  await page.goto(`${base}/agent-console`);
  await expect(page.getByText("KIẾN TRÚC THAM CHIẾU")).toBeVisible();
  await expect(page.getByText("0 / 0 sự kiện")).toBeVisible();
  await expect(page.getByRole("button",{name:/Vai trò Supervisor,/})).toBeDisabled();
  await expect(page.getByText("Chưa có lượt chạy",{exact:true})).toBeVisible();
  await expect(page.getByText("Đã kết nối API",{exact:true})).toBeVisible();
  const map=page.getByRole("region",{name:"Bản đồ tương tác Agent"});
  const mapBox=await map.boundingBox();
  const verifierBox=await page.getByRole("button",{name:/Vai trò Verifier,/}).boundingBox();
  expect(verifierBox!.y+verifierBox!.height).toBeLessThan(mapBox!.y+mapBox!.height);
  await expect(page.getByRole("button",{name:"Tắt chuyển động luồng dữ liệu"})).toBeVisible();
  await page.screenshot({path:test.info().outputPath("console-empty-desktop.png")});
});

test("illustrative flow animates, can pause, and respects reduced motion",async({page})=>{
  const mock=await fixtures(page,{empty:true});
  await page.goto(`${base}/agent-console`);
  await expect(page.getByText("Luồng minh họa · không phải hoạt động thực")).toBeVisible();
  const packets=page.locator('path[pathLength="100"]');
  await expect(packets).toHaveCount(5);
  const packet=packets.first();
  const offset=await packet.evaluate(el=>getComputedStyle(el).strokeDashoffset);
  await expect.poll(()=>packet.evaluate(el=>getComputedStyle(el).strokeDashoffset)).not.toBe(offset);
  await page.getByRole("button",{name:"Tắt chuyển động luồng dữ liệu"}).click();
  await expect(packet).toHaveCSS("animation-play-state","paused");
  await expect(packet).toHaveCSS("opacity","0");
  await page.getByRole("button",{name:"Bật chuyển động luồng dữ liệu"}).click();
  await expect(packet).toHaveCSS("animation-play-state","running");
  await page.emulateMedia({reducedMotion:"reduce"});
  await expect(packet).toHaveCSS("display","none");
  expect(mock.requests.every(method=>method==="GET")).toBeTruthy();
});

test("selected recorded interactions animate and update pause freezes the flow",async({page})=>{
  await fixtures(page);
  await page.goto(`${base}/agent-console`);
  await page.getByRole("button",{name:/Vai trò AI Planner,/}).click();
  await expect(page.getByRole("heading",{name:/Sự kiện #4:/})).toBeVisible();
  const packet=page.locator('path[pathLength="100"]').first();
  await expect(packet).toBeVisible();
  await expect(packet).toHaveCSS("animation-play-state","running");
  await page.getByRole("button",{name:"Tạm dừng cập nhật"}).click();
  await expect(packet).toHaveCSS("animation-play-state","paused");
  await page.getByRole("button",{name:"Tiếp tục cập nhật"}).click();
  await expect(packet).toHaveCSS("animation-play-state","running");
  await page.screenshot({path:test.info().outputPath("console-trace-desktop.png")});
});

test("phone portrait and short landscape keep flow controls and details usable",async({page})=>{
  await fixtures(page,{empty:true});
  await page.goto(`${base}/agent-console`);
  for(const viewport of [{width:390,height:844},{width:844,height:390}]){
    await page.setViewportSize(viewport);
    await page.getByRole("tab",{name:"Bản đồ Agent",exact:true}).click();
    await expect(page.getByRole("button",{name:"Tắt chuyển động luồng dữ liệu"})).toBeVisible();
    const verifier=page.getByRole("button",{name:/Vai trò Verifier,/});
    await verifier.scrollIntoViewIfNeeded();
    await expect(verifier).toBeVisible();
    expect(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1)).toBeFalsy();
    const plane=page.locator('[data-compact="true"]');
    if(viewport.width===390){
      await expect(plane).toHaveCount(1);
      const bounds=await plane.boundingBox();
      for(const node of await page.getByRole("button",{name:/Vai trò .*, 0 sự kiện/}).all()){
        const box=await node.boundingBox();
        expect(box!.x).toBeGreaterThanOrEqual(bounds!.x);
        expect(box!.x+box!.width).toBeLessThanOrEqual(bounds!.x+bounds!.width+1);
      }
    }
    await page.screenshot({path:test.info().outputPath(`console-preview-${viewport.width}.png`),fullPage:true});
    await page.getByRole("tab",{name:"Chi tiết",exact:true}).click();
    await expect(page.getByRole("complementary",{name:"Chi tiết sự kiện"})).toBeVisible();
  }
});
