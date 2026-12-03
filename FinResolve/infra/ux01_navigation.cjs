const { chromium, request } = require("playwright");
const { strict: assert } = require("node:assert");
const { randomUUID } = require("node:crypto");

const WEB = "http://web:3000";
const FIN = "http://api:8000/api/v1";
const hosts = new Set(["web", "api", "commerce-web", "commerce-api"]);
const variant = process.argv[2];
assert.ok(variant === "baseline" || variant === "candidate");
assert.match(process.env.UX01_PROJECT || "", /^finresolve-(?:ux01-(?:baseline|candidate|candidate-workflow)|(?:riec01|prpe01|uoi01)-adaptive-workflow)$/);

async function main() {
  const client = await request.newContext();
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, reducedMotion: "reduce" });
  await context.route("**/*", route => {
    const url = new URL(route.request().url());
    return /^https?:$/.test(url.protocol) && !hosts.has(url.hostname) ? route.abort("blockedbyclient") : route.fallback();
  });
  const access = process.env.UX01_CONTROLLER_TOKEN;
  const boot = await client.post(FIN + "/experience/bootstrap", {
    headers: { "X-Operator-Token": process.env.UX01_OPERATOR_TOKEN, ...(access && { "X-Demo-Session": access }) },
    data: {},
  });
  assert.equal(boot.status(), 200);
  const { session } = await boot.json();
  assert.equal(session.workspace_role, "CONTROLLER");
  await context.addInitScript(session => {
    if (location.hostname !== "web") return;
    sessionStorage.setItem("finresolve_experience_session_token_v1", session.token);
    sessionStorage.setItem("finresolve_demo_session_v1", JSON.stringify(session));
  }, session);
  const page = await context.newPage();
  page.setDefaultTimeout(12000);
  const reads = {};
  const writes = {};
  page.on("request", submission => {
    const path = new URL(submission.url()).pathname;
    if (!path.startsWith("/api/v1/")) return;
    const bucket = submission.method() === "GET" ? reads : writes;
    bucket[path] = (bucket[path] || 0) + 1;
  });
  const receipt = { render: variant, checks: {} };
  try {
    await page.goto(WEB + "/experience", { waitUntil: "domcontentloaded" });
    await page.getByText("Sức khỏe vận hành (Business Health)", { exact: true }).waitFor();
    // Fixed observation interval. The provider keeps its existing background cadence.
    await new Promise(resolve => setTimeout(resolve, 3000));
    receipt.overview = { reads: { ...reads }, writes: { ...writes }, windowMs:3000 };
    if (variant === "baseline") {
      console.log(JSON.stringify(receipt));
      return;
    }

    assert.equal(await page.getByText("Từ bằng chứng đến kết quả được kiểm chứng", { exact: true }).count(), 0);
    const menu = page.getByRole("button", {name:"Mở menu điều hướng"});
    await menu.focus();
    await page.keyboard.press("Enter");
    const dialog = page.getByRole("dialog", {name:"Điều hướng FinResolve"});
    await dialog.waitFor();
    assert.ok(await dialog.evaluate(element => element.contains(document.activeElement)));
    const mainLinks = await dialog.locator("nav > ul > li > a").allTextContents();
    assert.deepEqual(mainLinks, ["Tổng quan","Việc cần xử lý","Sự cố","Giám sát","Giao dịch & đối soát","Báo cáo"]);
    await page.keyboard.press("Escape");
    await dialog.waitFor({state:"hidden"});
    assert.ok(await menu.evaluate(element => document.activeElement === element));
    await menu.click();
    await dialog.getByRole("link",{name:"Việc cần xử lý",exact:true}).click();
    await page.waitForURL("**/experience/approvals");
    await page.getByRole("heading",{name:/Đề xuất đang chờ bạn phê duyệt/}).waitFor();
    await page.getByRole("link",{name:"Mở hộp việc MiniStore"}).click();
    await page.waitForURL("**/experience/business/caro?view=work");
    await page.getByRole("heading",{name:"Việc cần xử lý",exact:true}).waitFor();
    assert.equal(await page.getByRole("heading", {name:"Đối soát quyết toán",exact:true}).count(), 0);
    await page.getByRole("link",{name:"Tình hình vận hành",exact:true}).click();
    await page.getByRole("heading",{name:"Tình hình vận hành",exact:true}).waitFor();
    assert.equal(await page.getByRole("heading",{name:"Việc cần xử lý",exact:true}).count(), 0);
    assert.equal(writes["/api/v1/experience/bootstrap"], 1);
    assert.deepEqual(Object.keys(writes), ["/api/v1/experience/bootstrap"]);
    assert.equal(reads["/api/v1/experience/caro/work"], 1);
    receipt.checks.N1 = { mobileDestinations:mainLinks.length, workNavigation:true, caroDirectTab:true };
    receipt.checks.N3 = { focusTrap:true, escape:true, restored:true, mobileWidth:390 };
    receipt.checks.N5 = { bootstrapPosts:writes["/api/v1/experience/bootstrap"], caroWorkReads:reads["/api/v1/experience/caro/work"], businessWrites:0 };

    await page.route("**/api/v1/experience/analytics/guardian-impact",route=>route.fulfill({
      status:503,headers:{"access-control-allow-origin":WEB,"access-control-allow-credentials":"true"},json:{error:{message:"fixture source unavailable"}},
    }));
    await page.goto(WEB+"/experience/reports",{waitUntil:"domcontentloaded"});
    const reportError = page.getByRole("alert").filter({hasText:"Chưa đọc được báo cáo."});
    await reportError.waitFor();
    assert.deepEqual(await page.locator(".fr-facts dd").allTextContents(), ["—","—","—","Chưa đủ mẫu"]);
    await page.unroute("**/api/v1/experience/analytics/guardian-impact");
    await page.getByRole("button",{name:"Đọc lại báo cáo"}).click();
    await reportError.waitFor({state:"hidden"});
    assert.notEqual(await page.locator(".fr-facts dd").first().textContent(),"—");
    receipt.checks.N2 = { http503Explicit:true, noUnknownAsZero:true, retryReturnsSource:true };

    const before = writes["/api/v1/experience/case-workflow"] || 0;
    await page.goto(WEB+"/experience/sandbox?view=workflow");
    await page.getByRole("heading",{name:"Quy trình kiểm chứng",exact:true}).waitFor();
    await page.getByText("Từ bằng chứng đến kết quả được kiểm chứng",{exact:true}).waitFor();
    assert.equal(writes["/api/v1/experience/case-workflow"] || 0,before);
    const run = await client.post(FIN+"/experience/case-workflow",{
      headers:{"X-Demo-Session":session.token,"X-Idempotency-Key":randomUUID()},
      data:{scenario:"payment_sync",world_epoch:session.world_epoch},
    });
    assert.equal(run.status(),201);
    const { case_id: caseId } = await run.json();
    const matchedCase = page.waitForResponse(response =>
      response.request().method() === "GET" && response.url().endsWith("/experience/case-workflow/"+caseId) && response.ok()
    );
    await page.goto(WEB+"/experience?case="+encodeURIComponent(caseId));
    await matchedCase;
    assert.equal(writes["/api/v1/experience/case-workflow"] || 0,before);
    assert.equal(new URL(page.url()).searchParams.get("case"),caseId);
    await page.goto(WEB+"/agent-console?source=mission-control&case="+encodeURIComponent(caseId));
    await page.getByRole("heading",{name:/Không gian quan sát Agent/i}).first().waitFor();
    assert.equal(new URL(page.url()).searchParams.get("source"),"mission-control");
    assert.equal(new URL(page.url()).searchParams.get("case"),caseId);
    const list = await client.get(FIN + "/agent-console/runs?page=1&page_size=20", {headers:{"X-Demo-Session":session.token}});
    assert.equal(list.status(),200);
    const rows = await list.json();
    const runItems = rows.items || rows.runs || [];
    let recorded;
    for (const candidate of runItems) {
      if (!candidate.run_id) continue;
      const response = await client.get(FIN+"/agent-console/runs/"+encodeURIComponent(candidate.run_id)+"/events?after_seq=0&limit=50", {
        headers:{"X-Demo-Session":session.token},
      });
      if (!response.ok()) continue;
      const payload = await response.json();
      if ((payload.events || payload.items || []).length) {
        recorded = candidate;
        break;
      }
    }
    assert.ok(recorded, "No recorded trace in the isolated session");
    const params = new URLSearchParams({source:"mission-control",run:recorded.run_id});
    if (recorded.case_id) params.set("case",recorded.case_id);
    await page.goto(WEB+"/agent-console?"+params);
    await page.getByText(recorded.run_id, {exact:true}).first().waitFor();
    await page.getByRole("button",{name:"Tạm dừng cập nhật"}).click();
    await page.getByRole("button",{name:"Tiếp tục cập nhật"}).waitFor();
    await page.getByRole("button",{name:"Tiếp tục cập nhật"}).click();
    const replay = page.getByRole("button",{name:"Xem Replay lịch sử",exact:true});
    await replay.click();
    await page.getByRole("slider",{name:"Mốc replay"}).waitFor();
    await page.getByRole("button",{name:"Thoát replay",exact:true}).last().click();
    const download = page.waitForEvent("download");
    await page.getByRole("button",{name:"Xuất log",exact:true}).click();
    const exported = await download;
    const file = await exported.path();
    assert.ok(file);
    const safeLog = require("node:fs").readFileSync(file,"utf-8");
    assert.ok(safeLog.length && !safeLog.includes(session.token));
    const noAdmin = await client.get(FIN+"/admin/gemini-gateway/status");
    assert.ok([401,403,404].includes(noAdmin.status()));
    receipt.checks.N4 = { sixStepExactCase:caseId, noAutomaticCreate:true, consoleSource:"mission-control",
      recordedRun:recorded.run_id, pauseReplayExport:true, adminDenied:noAdmin.status() };
    console.log(JSON.stringify(receipt));
  } catch (error) {
    console.log(JSON.stringify({...receipt,failure:String(error.message).slice(0,520),path:new URL(page.url()).pathname}));
    process.exitCode=1;
  } finally { await browser.close(); await client.dispose(); }
}
main().catch(error=>{ console.error(String(error.message).slice(0,400)); process.exitCode=1; });
