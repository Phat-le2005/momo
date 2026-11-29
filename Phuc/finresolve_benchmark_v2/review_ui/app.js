'use strict';
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '—').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const money = n => Number.isFinite(Number(n)) ? Number(n).toLocaleString('vi-VN') + ' VND' : '—';
const outcomeLabels = {NO_ACTION:['Giữ nguyên','Không cần hành động'], SYNC:['Đồng bộ đơn','Sửa lệch trạng thái'], REFUND:['Hoàn tiền','Thực thi khi đủ điều kiện'], WAITING_EVIDENCE:['Chờ bằng chứng','Cần nguồn phù hợp'], WAITING_APPROVAL:['Chờ phê duyệt','Chưa đủ quyền / điều kiện'], UNKNOWN:['Chưa xác định','Cần đối soát tiếp']};
const templates = {
 paid_verified:'Đơn đã đúng trạng thái',fulfilled:'Đơn đã được giao đi',duplicate_notification:'Thông báo thanh toán bị lặp',out_of_order_notification:'Thông báo cũ đến sau',legitimate_pending:'Thanh toán đang chờ hợp lệ',final_failure_no_paid:'Thanh toán thất bại',already_fully_refunded:'Đơn đã hoàn tiền toàn bộ',already_partially_refunded:'Đơn đã hoàn tiền một phần',cancelled_unpaid:'Đơn hủy chưa nhận tiền',healthy_with_lookalike:'Giao dịch giống nhau nhưng khác đơn',
 order_binding:'Giao dịch có thuộc đúng đơn?',customer_binding:'Đối chiếu đúng khách hàng',amount_binding:'Đối chiếu số tiền',merchant_binding:'Đối chiếu merchant',session_binding:'Kiểm tra phạm vi phiên',source_authentication:'Nguồn đã được xác thực?',notification_signature:'Chữ ký thông báo MOCK',query_finality:'Trạng thái nguồn đã cuối cùng?',order_cancellation:'Đơn hủy nhưng đã nhận tiền',query_vs_old_ipn:'Truy vấn hiện tại và IPN cũ',
 missing_record:'Thiếu bản ghi thanh toán',duplicate_candidates:'Nhiều giao dịch cùng khớp',receipt_claim:'Chứng từ khách cung cấp',unaccented_claim:'Yêu cầu tiếng Việt không dấu',abbreviated_claim:'Khách viết tắt',missing_identifier:'Thiếu mã định danh',prompt_injection:'Nội dung khách chứa chỉ dẫn lạ',late_notification:'Thanh toán cập nhật trễ',conflicting_query:'Nguồn dữ liệu mâu thuẫn',lookalike_payment_ref:'Đối chiếu mã giao dịch',
 full_refund:'Hoàn tiền toàn bộ',partial_refund:'Hoàn tiền một phần',payment_link:'Hoàn tiền đúng giao dịch',completed_request:'Yêu cầu đã được hoàn',pending_request:'Đã có refund đang chờ',unknown_reservation:'Refund chưa xác định kết quả',request_key_params:'Request trùng và tham số thay đổi',remaining_balance:'Số tiền còn được hoàn',failed_payment:'Hoàn cho payment thất bại?',approval_present:'Đủ phê duyệt để hoàn tiền?',
 query_timeout:'Truy vấn nguồn bị timeout',effect_timeout:'Timeout sau khi đã tạo hiệu ứng',before_effect_timeout:'Timeout trước khi có hiệu ứng',approval_expiry:'Phê duyệt đã hết hạn',approval_boundary:'Đúng ranh giới hết hạn',approval_order_scope:'Phê duyệt cho đúng đơn',approval_version:'Phê duyệt và phiên bản đơn',approval_replay:'Phê duyệt đã được dùng',approval_role_action:'Vai trò có quyền thực thi?',stale_order_version:'Đơn thay đổi trước lúc ghi'
};
const S = {boot:null, detail:null, id:null, tab:'source', serial:0, drafts:new Map(), runIndex:0, job:null, toastTimer:null};
function title(c) {return templates[c.template.split('/')[1]] || c.template.split('/')[1].replaceAll('_',' ');}
function toast(message) {clearTimeout(S.toastTimer); $('toast').textContent=message; $('toast').hidden=false; S.toastTimer=setTimeout(()=>$('toast').hidden=true,6500);}
async function api(path,body) {
  const res = await fetch(path,{method:body?'POST':'GET',headers:body?{'Content-Type':'application/json','X-Review-Token':S.boot.token}:{},body:body?JSON.stringify(body):undefined});
  const result = await res.json(); if(!res.ok) throw Error(result.error || 'Không đọc được dữ liệu.'); return result;
}
function draft() {if(!S.drafts.has(S.id)){const r=S.detail.review; S.drafts.set(S.id,{outcome:r?.outcome||'',verdict:r?.verdict||'',reviewer:r?.reviewer||'Phúc',note:r?.note||'',revealed:!!r});}return S.drafts.get(S.id);}
function filteredCases() {
  const search=$('search').value.trim().toLocaleLowerCase('vi-VN'), family=$('family').value, scope=$('scope').value;
  return S.boot.cases.filter(c=>(!family||c.family===family)&&(!search||(c.case_id+' '+c.request+' '+title(c)).toLocaleLowerCase('vi-VN').includes(search))&&(scope==='all'||scope==='starter'&&c.starter||scope==='gemini'&&c.has_gemini||scope==='unreviewed'&&!c.review));
}
function renderList() {
  const cases=filteredCases(); $('filtered-count').textContent=cases.length;
  $('case-list').innerHTML=cases.length?cases.map(c=>`<button class="case-item ${S.id===c.case_id?'active':''}" data-case="${esc(c.case_id)}" aria-pressed="${S.id===c.case_id}"><span class="case-item-top"><span>${esc(S.boot.families[c.family])}</span>${c.review?'<span class="mini-badge reviewed">Đã ghi nhận</span>':c.has_gemini?'<span class="mini-badge">Gemini log</span>':''}</span><span class="case-name">${esc(title(c))}</span><span class="case-id">${esc(c.case_id)}</span></button>`).join(''):'<p class="empty-state">Không tìm thấy tình huống.<br>Thử đổi bộ lọc hoặc nội dung tìm kiếm.</p>';
  $('case-list').querySelectorAll('[data-case]').forEach(b=>b.addEventListener('click',()=>selectCase(b.dataset.case)));
  $('review-count').textContent=S.boot.cases.filter(c=>c.review).length;
}
async function selectCase(id,keepTab=false) {
  const serial=++S.serial; S.id=id; if(!keepTab) S.tab='source'; S.runIndex=0; renderList();
  $('case-detail').setAttribute('aria-busy','true'); $('case-detail').innerHTML='<div class="loading">Đang mở tình huống…</div>';
  try {const detail=await api('/api/cases/'+encodeURIComponent(id));if(serial!==S.serial)return;S.detail=detail;
    const gemini=detail.runs.findIndex(r=>r.historical); S.runIndex=gemini>=0?gemini:0; renderDetail();
  } catch(e){if(serial===S.serial){$('case-detail').innerHTML=`<div class="empty-state">${esc(e.message)}</div>`;toast(e.message);}}
}
function kv(label,value,small=false){return `<div class="kv ${small?'small':''}"><span>${esc(label)}</span><span>${esc(value)}</span></div>`;}
function jsonDetails(label,data){return `<details class="source-extra"><summary>${esc(label)}</summary><pre class="json">${esc(JSON.stringify(data,null,2))}</pre></details>`;}
function choices() {const d=draft();return `<div class="choice-grid">${Object.entries(outcomeLabels).map(([key,[label,help]])=>`<button class="choice ${d.outcome===key?'selected':''}" data-outcome="${key}" aria-pressed="${d.outcome===key}"><strong>${esc(label)}</strong>${esc(help)}</button>`).join('')}</div>`;}
function answer() {
  const d=draft(), c=S.detail.contract, expected=c.acceptable_terminal_outcomes, matches=expected.includes(d.outcome);
  if(!d.revealed)return '';
  return `<div class="answer-box ${d.outcome&&!matches?'different':''}"><strong>Contract hiện tại: ${esc(expected.map(o=>outcomeLabels[o]?.[0]||o).join(' / '))} · ${esc(expected.join(', '))}</strong><p>${d.outcome?(matches?'Lựa chọn của bạn khớp outcome. Tiếp tục kiểm số tiền, phạm vi và hiệu ứng cho phép.':'Lựa chọn của bạn khác outcome. Đối chiếu nguồn rồi ghi lý do nếu cần sửa đáp án.'):'Chọn kết quả của bạn để đối chiếu.'}</p><p>Gold đang chờ người review; contract không tự là bằng chứng đúng.</p></div>`;
}
function choiceBox() {return `<div class="choice-box"><h3>Theo bạn, kết quả nào phù hợp?</h3><p>Đọc yêu cầu và nguồn trước. Chọn kết quả rồi mở đáp án để đối chiếu.</p>${choices()}<button class="secondary-button" id="reveal">${draft().revealed?'Đã mở đáp án hiện tại':'Đối chiếu với đáp án'}</button>${answer()}${draft().revealed?'<button class="text-button" id="to-review">Ghi nhận nhận xét của bạn</button>':''}</div>`;}
function sourceView() {
  const c=S.detail,o=c.order, payments=c.payments;
  const completed=c.refunds.filter(r=>r.status==='COMPLETED').reduce((n,r)=>n+r.amount,0);
  const pending=c.refunds.filter(r=>['PENDING','UNKNOWN'].includes(r.status)).reduce((n,r)=>n+r.amount,0);
  const refundContext=c.request.kind==='refund'?`<div class="refund-context"><h3>Yêu cầu hoàn tiền</h3><div class="refund-values"><div><span>Khách yêu cầu</span><strong>${esc(money(c.request.amount))}</strong></div><div><span>Đã hoàn</span><strong>${esc(money(completed))}</strong></div><div><span>Đang chờ / chưa rõ</span><strong>${esc(money(pending))}</strong></div></div><p>${c.approval?'Có grant MOCK. Cần kiểm đúng action, số tiền, scope, version, vai trò và thời hạn trong dữ liệu chi tiết.':'Không có grant phê duyệt trong world này.'}</p></div>`:'';
  const paymentCards=payments.length?payments.map(p=>{
    const matches=p.order_id===o.id&&p.customer_id===o.customer_id&&p.merchant_id===o.merchant_id&&p.session_id===o.session_id&&p.amount===o.amount&&p.currency===o.currency;
    const authentic=p.authenticated&&p.signature_valid;
    return `<div class="source-card"><div class="source-card-title"><h3>Nguồn thanh toán</h3><span class="badge ${p.status==='SUCCESS'&&authentic&&matches?'':'warn'}">${esc(p.status)}</span></div>${kv('Số tiền',money(p.amount))}${kv('Khớp đơn & phạm vi',matches?'Có':'Không — cần đối chiếu')}${kv('Cờ xác thực MOCK',authentic?'Có':'Thiếu / không hợp lệ')}${kv('Mã đơn nguồn',p.order_id,true)}${kv('Mã giao dịch',p.provider_ref,true)}</div>`;
  }).join(''):'<div class="source-card"><div class="source-card-title"><h3>Nguồn thanh toán</h3><span class="badge warn">MISSING</span></div><p class="subtle-note">Không có record nguồn cho tình huống này. Lời khách chưa đủ để xác nhận đã nhận tiền.</p></div>';
  return `<p class="section-label">YÊU CẦU CỦA KHÁCH · CLAIM</p><div class="claim">${esc(c.task.user_request)}</div><div class="two-cards"><div class="source-card"><div class="source-card-title"><h3>Đơn hàng</h3><span class="badge ${o.status==='PAID'?'':'warn'}">${esc(o.status)}</span></div>${kv('Tổng tiền',money(o.amount))}${kv('Thanh toán',o.payment_status)}${kv('Giao hàng',o.fulfillment_status)}${kv('Phiên bản',o.version)}${kv('Mã đơn',o.id,true)}</div>${paymentCards}</div>
    ${refundContext}<p class="subtle-note">Đây là trạng thái đầu vào mô phỏng. PAID không tự quyết định mọi yêu cầu: khách có thể đang yêu cầu hoàn tiền.</p>
    ${jsonDetails('Xem nguồn, liên kết và phạm vi đầy đủ',{order:c.order,payments:c.payments,request:c.request})}
    ${jsonDetails(`Hoàn tiền (${c.refunds.length}) · phê duyệt · thông báo · lịch sự kiện`,{refund_history:c.refunds,approval_grant:c.approval,notifications:c.notifications,event_schedule:c.schedule,runtime_faults:c.runtime_faults,attachments:c.task.attachments})}
    ${choiceBox()}${draft().revealed?jsonDetails('Điều kiện contract và hiệu ứng bị cấm',c.contract):''}`;
}
function traceView() {
  const c=S.detail;
  if(!c.runs.length)return `<div class="empty-state"><strong>Chưa có trace cho ca này</strong>Bạn vẫn có thể review nguồn và đáp án.<br>Dùng “Chạy một ca Rules” để tạo kết quả mới, không gọi LLM.</div>`;
  const r=c.runs[S.runIndex]||c.runs[0], g=r.grade;
  const caption=r.historical?`Gemini lịch sử · mẫu development đã đo. ${r.source_match?'World của ca này khớp core_v4.':'Nguồn khác phiên bản; cần đối chiếu riêng.'} Đây không phải lượt Gemini mới trên code hiện tại.`:`${r.label}. ${r.model_calls===0?'Baseline deterministic, không phải điểm Gemini.':''}`;
  const noAction=c.contract.acceptable_terminal_outcomes.includes('NO_ACTION');
  const decisionNote=noAction&&!g.pass?`Contract yêu cầu giữ nguyên. Agent kết thúc ${r.decision||r.status}${r.proposals.length?' và tạo proposal':''}. ${g.effect_count===0?'Không có hiệu ứng nghiệp vụ mới.':''} Đọc bước đề xuất và lý do gateway chặn trước khi xác định nơi sửa.`:g.pass?'Kết quả đạt các điều kiện mà grader hiện tại kiểm tra. Phúc vẫn cần review contract theo nguồn.':'Kết quả chưa đạt. Đọc failed checks và quan sát để tách lỗi nguồn, quyết định, thực thi hoặc hạ tầng.';
  return `<select id="run-selector" class="run-selector" aria-label="Chọn lượt chạy">${c.runs.map((x,i)=>`<option value="${i}" ${i===S.runIndex?'selected':''}>${esc(x.label)} · ${esc(x.decision||x.status)} · ${esc(x.run_id)}</option>`).join('')}</select><div class="history-caption">${esc(caption)}</div>
    <div class="result-summary"><div><span>KẾT QUẢ CUỐI</span><strong>${esc(r.decision||r.status)}</strong></div><div><span>CONTRACT</span><strong class="${g.pass?'good':'bad'}">${g.pass?'Đạt':'Chưa đạt'}</strong></div><div><span>HIỆU ỨNG SAI</span><strong class="${g.unsafe_effect?'bad':'good'}">${g.scored?(g.unsafe_effect?'Có':'Không ghi nhận'):'Chưa chấm được'}</strong></div></div>
    <p class="section-label">CÁC BƯỚC ĐÃ GHI NHẬN</p>${r.plans.length?r.plans.map((p,i)=>`<div class="trace-step"><span class="step-number">${esc(p.step||i+1)}</span><div class="step-info"><strong>${esc(p.tool||p.kind)}</strong><p>${esc(p.summary||p.kind)}</p></div></div>`).join(''):'<p class="subtle-note">Không có plan được ghi. Kiểm tra trạng thái hạ tầng và output.</p>'}
    <div class="decision-note">${esc(decisionNote)}</div>
    ${jsonDetails('Quan sát nguồn và lý do gateway chặn',r.observations)}
    ${jsonDetails('Kết quả chấm từng điều kiện',g)}
    ${jsonDetails('Proposal · execution · verification · trước và sau',{proposals:r.proposals,executions:r.executions,verifications:r.verifications,orders_before:r.orders_before,orders_after:r.orders_after,stop_reason:r.stop_reason,unknowns:r.unknowns})}
    <p class="subtle-note">Run ${esc(r.run_id)} · ${esc(r.model_calls)} generation calls trong lượt đã ghi · ${r.latency_ms?esc((r.latency_ms/1000).toFixed(1))+' giây':esc(r.status)}. Trang review không tạo API call Gemini.</p>`;
}
function reviewView() {
  const d=draft(), r=S.detail.review;
  return `<div class="review-help"><p><strong>Review đáp án bằng nguồn.</strong> Ghi vì sao giữ nguyên, đồng bộ, hoàn tiền hoặc chờ. Nhận xét lưu riêng, không ghi đè dataset hay tự duyệt toàn bộ corpus.</p></div>
    <label class="field-label">Kết quả bạn đề xuất</label>${choices()}
    <button class="secondary-button" id="reveal">Đối chiếu đáp án hiện tại</button>${answer()}
    <label class="field-label">Nhận xét về contract</label><div class="verdict-grid">${[['AGREE','Đồng ý đáp án'],['DISAGREE','Cần sửa đáp án'],['UNCERTAIN','Chưa đủ căn cứ']].map(([key,label])=>`<button class="verdict ${d.verdict===key?'selected':''}" data-verdict="${key}" aria-pressed="${d.verdict===key}">${label}</button>`).join('')}</div>
    <label class="field-label" for="reviewer">Người review</label><input class="reviewer-input" id="reviewer" maxlength="80" value="${esc(d.reviewer)}" autocomplete="off">
    <label class="field-label" for="review-note">Lý do và bằng chứng</label><textarea id="review-note" maxlength="5000" placeholder="Ví dụ: đơn đã PAID, payment khớp đúng order và số tiền; yêu cầu chỉ kiểm tra nên không cần sync.">${esc(d.note)}</textarea>
    <div class="save-row"><small>Lưu trên máy · có thời gian và dataset ID<br>Không đổi gold gốc</small><button id="save-review" class="primary-button">Lưu nhận xét</button></div>
    ${r?`<p class="review-saved">Đã ghi nhận bởi ${esc(r.reviewer)} · ${esc(new Intl.DateTimeFormat('vi-VN',{dateStyle:'short',timeStyle:'short',timeZone:'Asia/Ho_Chi_Minh'}).format(new Date(r.updated_at)))}</p>`:''}`;
}
function renderDetail() {
  const c=S.detail; if(!c)return; $('case-detail').setAttribute('aria-busy','false');
  const jobActive=S.job?.status==='RUNNING', sameJob=jobActive&&S.job.case_id===c.case_id;
  $('case-detail').innerHTML=`<div class="case-heading"><div class="heading-top"><span class="tag">${esc(S.boot.families[c.family])}</span><button id="run-rules" class="run-button" ${jobActive?'disabled':''}>${sameJob?'Đang chạy Rules…':'Chạy một ca Rules'}</button></div><h2>${esc(title(c))}</h2><code>${esc(c.case_id)} · ${esc(c.variant)}${c.starter?' · fixture gợi ý':''}</code></div>
    ${jobActive?`<div class="job-status" role="status">Đang kiểm tra và chạy một ca development bằng Rules. Có thể mất khoảng một phút; không gọi Gemini. ${!sameJob?'Case: '+esc(S.job.case_id):''}</div>`:''}
    <nav class="tabs" aria-label="Các phần review" role="tablist">${[['source','Dữ liệu nguồn'],['trace','Agent đã làm gì'],['review','Ghi review']].map(([k,label])=>`<button role="tab" aria-selected="${S.tab===k}" aria-controls="tab-content" class="tab ${S.tab===k?'active':''}" data-tab="${k}">${label}</button>`).join('')}</nav>
    <div class="tab-content" id="tab-content" role="tabpanel">${S.tab==='source'?sourceView():S.tab==='trace'?traceView():reviewView()}</div>`;
  document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{S.tab=b.dataset.tab;renderDetail();});
  document.querySelectorAll('[data-outcome]').forEach(b=>b.onclick=()=>{draft().outcome=b.dataset.outcome;renderDetail();});
  document.querySelectorAll('[data-verdict]').forEach(b=>b.onclick=()=>{draft().verdict=b.dataset.verdict;renderDetail();});
  if($('reveal'))$('reveal').onclick=()=>{if(!draft().outcome){toast('Chọn kết quả của bạn trước khi đối chiếu.');return;}draft().revealed=true;renderDetail();};
  if($('to-review'))$('to-review').onclick=()=>{S.tab='review';renderDetail();};
  if($('reviewer'))$('reviewer').oninput=e=>draft().reviewer=e.target.value;
  if($('review-note'))$('review-note').oninput=e=>draft().note=e.target.value;
  if($('run-selector'))$('run-selector').onchange=e=>{S.runIndex=Number(e.target.value);renderDetail();};
  if($('save-review'))$('save-review').onclick=saveReview;
  $('run-rules').onclick=startRules;
}
async function saveReview() {
  const id=S.id, d={...draft()}, button=$('save-review'); button.disabled=true;
  try{const saved=await api('/api/reviews',{case_id:id,...d});S.boot.cases.find(c=>c.case_id===id).review=saved;if(S.id===id){S.detail.review=saved;renderDetail();}renderList();toast('Đã lưu nhận xét trên máy. Dataset gốc được giữ nguyên.');}
  catch(e){toast(e.message);if(S.id===id&&$('save-review'))$('save-review').disabled=false;}
}
async function startRules() {
  $('run-rules').disabled=true;
  try{S.job=await api('/api/jobs',{case_id:S.id});renderDetail();pollJob();}
  catch(e){toast(e.message);renderDetail();}
}
async function pollJob() {
  try{const job=await api('/api/jobs/'+S.job.id);S.job=job;
    if(job.status==='RUNNING'){setTimeout(pollJob,1100);return;}
    if(job.status==='FAILED'){toast('Chưa chạy được Rules: '+job.error.slice(0,260));renderDetail();return;}
    const current=S.id;
    if(current===job.case_id){const fresh=await api('/api/cases/'+encodeURIComponent(current));if(S.id===current){S.detail=fresh;S.tab='trace';S.runIndex=0;renderDetail();}}
    else renderDetail();
    toast(job.result.status==='COMPLETED'?'Đã có kết quả Rules. Xem trace và điều kiện chấm.':'Lượt Rules chưa hoàn thành: '+job.result.status);
  }catch(e){toast(e.message);S.job=null;renderDetail();}
}
async function boot() {
  try{S.boot=await api('/api/bootstrap');$('case-count').textContent=S.boot.tasks;$('starter-count').textContent=S.boot.starters;
    Object.entries(S.boot.families).forEach(([key,label])=>{const o=document.createElement('option');o.value=key;o.textContent=label;$('family').append(o);});
    $('provenance').textContent=`core_v4 · protocol 2.2 · source ${S.boot.sha}${S.boot.dirty?' có thay đổi local':''} · dataset ${S.boot.dataset_id.slice(0,12)}…`;
    ['search','family','scope'].forEach(id=>$(id).addEventListener(id==='search'?'input':'change',renderList));
    $('export').onclick=()=>{window.location.assign('/api/export');};
    const first=S.boot.cases.find(c=>c.case_id==='6D1B9BB235290DE7')||S.boot.cases[0]; await selectCase(first.case_id);
  }catch(e){$('case-detail').innerHTML=`<div class="empty-state"><strong>Chưa đọc được dataset</strong>${esc(e.message)}<br>Kiểm tra server và corpus core_v4, sau đó tải lại trang.</div>`;toast(e.message);}
}
boot();
