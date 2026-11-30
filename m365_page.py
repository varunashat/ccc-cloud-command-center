"""Portal page, public customer invitation page, and HTTP routes for the Microsoft 365 assessment."""
import html
import json
import urllib.parse

import m365_catalog as cat
import m365_service as svc
import m365_store as st

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Microsoft 365 assessment</title>
<style>
:root{--bg:#0b1220;--p:#111a2e;--p2:#16213a;--line:#24324f;--t:#e7ecf6;--m:#8fa0c0;--a:#4da3ff;--g:#34d399;--r:#f87171;--y:#fbbf24}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--t);font:14px/1.45 Segoe UI,system-ui,sans-serif}.wrap{max-width:1380px;margin:0 auto;padding:18px}a{color:var(--a)}
.hero{background:linear-gradient(120deg,#0f2a52,#13203b);border:1px solid var(--line);border-radius:14px;padding:18px 22px}.hero h1{margin:0;font-size:22px}.hero p{margin:4px 0 0;color:var(--m)}
.card{background:var(--p);border:1px solid var(--line);border-radius:12px;padding:14px;margin:14px 0}.card h2{margin:0 0 10px;font-size:15px}
label{display:block;color:var(--m);font-size:12.5px;margin:8px 0 3px}select,input,textarea{width:100%;background:var(--p2);border:1px solid var(--line);color:var(--t);border-radius:8px;padding:7px 10px;font:inherit}
.g{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}.btn{background:var(--a);color:#06101f;border:0;border-radius:8px;padding:8px 14px;font-weight:600;cursor:pointer;margin:10px 6px 0 0}.btn.s{background:var(--p2);color:var(--t);border:1px solid var(--line)}.btn:disabled{opacity:.5}
table{border-collapse:collapse;width:100%}th,td{padding:6px 8px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}th{color:var(--m);position:sticky;top:0;background:var(--p)}.scr{overflow:auto;max-height:540px}
.note{color:var(--m);font-size:12.5px}.tabs{display:flex;gap:6px;flex-wrap:wrap;margin:14px 0 0}.tabs button{background:var(--p2);color:var(--t);border:1px solid var(--line);border-radius:8px 8px 0 0;padding:7px 12px;cursor:pointer}.tabs button.on{border-color:var(--a);color:var(--a)}
.kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px}.kpi div{background:var(--p2);border:1px solid var(--line);border-radius:10px;padding:10px}.kpi b{display:block;font-size:20px}
.pill{display:inline-block;border-radius:99px;padding:1px 9px;font-size:12px;font-weight:600}.passed{background:#10281f;color:#6ee7b7}.gap{background:#4a1d1d;color:#fca5a5}.not_assessed{background:#2a3350;color:#b6c3e6}.not_applicable{background:#26262e;color:#a1a1aa}
.High{color:#fca5a5}.Medium{color:#fbd56a}.Low{color:#9ae6b4}.bar{height:8px;background:var(--line);border-radius:4px;overflow:hidden;display:flex}.bar i{display:block;height:100%}.warn{border:1px solid #6b4f12;background:#2a2108;border-radius:10px;padding:10px;margin:10px 0}
details{border-bottom:1px solid var(--line);padding:6px 0}summary{cursor:pointer}pre{white-space:pre-wrap;background:var(--p2);padding:8px;border-radius:8px;font-size:12px}.hide{display:none}
</style></head><body><div class="wrap">__CGNAV__
<div class="hero"><h1>Microsoft 365 Security, Governance and Audit Review</h1><p>Evidence-based, read-only. Collects configuration through Microsoft Graph, applies fixed versioned rules, and reports what is a gap, what passed and what could not be assessed. It does not prove full visibility and is not a penetration test.</p></div>
<div class="card"><h2>1 · Customer and connection</h2><div id="setup" class="note"></div><div class="g"><div><label>Customer</label><select id="csel"></select></div><div><label>New customer name</label><input id="cname" placeholder="Group name"><button class="btn s" id="cadd">Add customer</button></div></div>
<div id="cust" class="note"></div>
<div class="g"><div class="card" style="margin:8px 0"><h2>Option A · Assessor sign-in</h2><div class="note">Uses your own CCC Microsoft sign-in, already authorised by the customer for this review. Needs a role in the customer tenant (Global Reader plus Reports Reader, or equivalent). Azure Reader gives no Microsoft 365 access.</div><label>Directories you can access (same list as Client Inventory)</label><select id="adir"><option value="">Loading...</option></select><button class="btn" id="aadd">Add selected</button><button class="btn s" id="aall">Add all</button><div class="note" style="margin-top:8px">Or enter a tenant id or domain by hand:</div><input id="atid"><button class="btn s" id="aset">Use option A for this customer</button><button class="btn s" id="aready">Check my access</button><div id="aout" class="note"></div></div>
<div class="card" style="margin:8px 0"><h2>Option B · Customer signs in</h2><div class="note">A secure, expiring, single-use link. The customer reviews what is collected, signs in on Microsoft's page and approves. We never see their password.</div><label>Expected tenant id or domain (optional, enforced)</label><input id="btid"><label>Valid for (hours)</label><input id="bhrs" value="72"><button class="btn" id="binv">Create invitation</button><div id="bout" class="note"></div></div>
<div class="card" style="margin:8px 0"><h2>Option C · Customer-approved application</h2><div class="note">The customer registers an application with read-only application permissions and shares its id and a secret. The secret is stored encrypted, with an expiry date, and can be revoked here.</div><label>Tenant id</label><input id="ctid"><label>Application (client) id</label><input id="capp"><label>Client secret</label><input id="csec" type="password" autocomplete="off"><label>Secret expires (YYYY-MM-DD)</label><input id="cexp"><button class="btn" id="cset">Connect application</button><div id="cout" class="note"></div></div></div>
<button class="btn s" id="revoke">Revoke stored access</button><button class="btn s" id="delev">Delete collected evidence</button><span class="note"> Revoking access and deleting evidence are separate. Signing out is not revocation.</span></div>
<div class="card"><h2>2 · Collect</h2><button class="btn" id="run">Run collection</button><button class="btn s" id="cancel">Cancel</button><button class="btn s" id="resume">Resume last run</button><span id="prog" class="note"></span><div class="g"><div><label>Run</label><select id="rsel"></select></div></div></div>
<div class="tabs" id="tabs"></div><div id="view" class="card"></div></div>
<script>
const $=id=>document.getElementById(id),esc=s=>String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let S=null,C=null,RUN=null,TAB='overview',F={domain:'',result:'',sev:''};
async function api(p,b){const r=await fetch(p,b?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)}:{});const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.error||('HTTP '+r.status));return j}
const cid=()=>$('csel').value; function ccReauth(host,why){host.innerHTML='<div class="warn" style="border:1px solid #6b4f12;background:#2a2108;border-radius:10px;padding:10px;margin:10px 0">'+(why||'Your Microsoft sign-in has expired. This happens after the app is updated.')+' <button class="btn" id="rsgn" style="margin:0 6px">Sign in again</button><span id="rsgo" class="note"></span></div>'; document.getElementById('rsgn').onclick=function(){var o=document.getElementById('rsgo');o.textContent=' Starting...';fetch('/auth/device',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}).then(function(r){return r.json()}).then(function(d){if(d.error){o.textContent=' '+d.error;return} o.innerHTML=' Open <a href="'+d.url+'" target="_blank" rel="noopener">'+d.url+'</a> and enter the code <b style="font-size:18px;letter-spacing:2px">'+d.code+'</b>'; (function p(){fetch('/auth/poll',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({fid:d.fid})}).then(function(r){return r.json()}).then(function(s){if(s.status==='done'){o.textContent=' Signed in. Reloading...';location.reload()}else if(s.status==='failed'){o.textContent=' Sign-in failed. Try again.'}else setTimeout(p,2500)})})()})}} 
async function load(){S=await api('/ai/m365/state');$('setup').innerHTML=S.setup.needs.length?'<div class="warn">Options B and C need setup: '+esc(S.setup.needs.join(', '))+'. Option A works now. Redirect URI to register: <b>'+esc(S.setup.redirect_uri||'(set CCC_PUBLIC_URL)')+'</b></div><details><summary>Setup steps for options B and C</summary>'+S.setup.steps.map(x=>'<p><b>'+esc(x['for'])+' · '+esc(x.title)+'</b><br>'+esc(x.detail)+'</p>').join('')+'</details>':'Connection setup complete.';
$('csel').innerHTML=S.customers.map(c=>'<option value="'+c.id+'">'+esc(c.name)+'</option>').join('')||'<option value="">No customers yet</option>';await pick()}
async function pick(){if(!cid()){$('cust').textContent='';$('rsel').innerHTML='';RUN=null;draw();return}C=await api('/ai/m365/customer?id='+cid());$('cust').innerHTML='Status: <b>'+esc(C.customer.status)+'</b> · option '+esc(C.customer.option||'none')+' · tenant '+esc(C.customer.tenant_id||'not bound')+(C.customer.consent&&C.customer.consent.expires?' · credential expires '+esc(C.customer.consent.expires):'');
$('rsel').innerHTML=C.runs.map(r=>'<option value="'+r.id+'">'+esc((r.started||'').slice(0,16))+' · '+esc(r.status)+'</option>').join('');await loadrun()}
async function loadrun(){RUN=$('rsel').value?await api('/ai/m365/run?cid='+cid()+'&id='+$('rsel').value):null;draw();if(RUN&&RUN.status==='running')setTimeout(async()=>{if(RUN&&RUN.status==='running'){await pick()}},3000);$('prog').textContent=RUN&&RUN.status==='running'?' Collecting '+(RUN.progress.current||'')+' ('+RUN.progress.done+'/'+RUN.progress.total+')':(RUN&&RUN.error?' '+RUN.error:'')}
const TABS=[['overview','Overview'],['controls','Controls and evidence'],['subs','Subsidiaries'],['access','Privileged access'],['lic','Licensing'],['plan','Plan 30/60/90'],['stmt','Customer statements'],['tests','Practical tests'],['hist','History and drift'],['matrix','Permissions matrix'],['audit','Audit trail'],['chat','Ask about this assessment']];
function draw(){$('tabs').innerHTML=TABS.map(t=>'<button class="'+(t[0]===TAB?'on':'')+'" data-t="'+t[0]+'">'+t[1]+'</button>').join('');$('tabs').querySelectorAll('button').forEach(b=>b.onclick=()=>{TAB=b.dataset.t;draw()});VIEWS[TAB]()}
const pill=r=>'<span class="pill '+r+'">'+r.replace('_',' ')+'</span>';
const need=()=>{if(!RUN){$('view').innerHTML='<div class="note">Choose a customer, connect, and run a collection first.</div>';return false}if(!RUN.checks||!RUN.checks.length){$('view').innerHTML='<div class="note">This run has no results yet ('+esc(RUN.status)+'). '+esc(RUN.error||'')+'</div>';return false}return true};
const VIEWS={
overview(){if(!need())return;const t=RUN.summary.total,d=RUN.summary.domains;let h='<div class="kpi"><div>Controls<b>'+t.total+'</b></div><div>Assessed<b>'+t.assessed+'</b></div><div>Passed<b style="color:var(--g)">'+t.passed+'</b></div><div>Gaps<b style="color:var(--r)">'+t.gap+'</b></div><div>Not assessed<b>'+t.not_assessed+'</b></div><div>Not applicable<b>'+t.not_applicable+'</b></div></div><p class="note">'+esc(t.note)+' There is no composite score: coverage is shown with its denominator.</p>';
if(RUN.secure_score)h+='<p class="note">Microsoft Secure Score (Microsoft\'s own figure, kept separate): <b>'+RUN.secure_score.current+' of '+RUN.secure_score.max+'</b></p>';
h+='<h3>Coverage by domain</h3><table><tr><th>Domain</th><th>Controls</th><th>Passed</th><th>Gaps</th><th>Not assessed</th><th>N/A</th><th></th></tr>'+Object.entries(d).map(([k,v])=>'<tr><td>'+esc(k+' '+v.name)+'</td><td>'+v.total+'</td><td>'+v.passed+'</td><td>'+v.gap+'</td><td>'+v.not_assessed+'</td><td>'+v.not_applicable+'</td><td style="width:200px"><div class="bar"><i style="width:'+100*v.passed/v.total+'%;background:var(--g)"></i><i style="width:'+100*v.gap/v.total+'%;background:var(--r)"></i><i style="width:'+100*v.not_assessed/v.total+'%;background:#4a5a85"></i></div></td></tr>').join('')+'</table>';
h+='<h3>Collection health</h3><table><tr><th>Collector</th><th>Status</th><th>HTTP</th><th>Collected</th><th>Detail</th></tr>'+Object.entries(RUN.collectors).map(([k,v])=>'<tr><td>'+esc(k)+'</td><td>'+pill(v.status==='ok'?'passed':v.status==='partial'?'not_applicable':'gap').replace(/passed|gap|not applicable/,v.status)+'</td><td>'+(v.http||'')+'</td><td>'+esc((v.collected_at||'').slice(0,19))+'</td><td>'+esc(v.error||(v.truncated?'Truncated at the safety limit':''))+'</td></tr>').join('')+'</table>';
h+='<p><a class="btn s" href="/ai/m365/xlsx?cid='+cid()+'&id='+RUN.id+'">Excel workbook</a><a class="btn s" href="/ai/m365/pdf?cid='+cid()+'&id='+RUN.id+'">Executive PDF</a></p>';$('view').innerHTML=h},
controls(){if(!need())return;const doms=[...new Set(RUN.checks.map(c=>c.domain+'|'+c.domain_name))];const rows=RUN.checks.filter(c=>(!F.domain||c.domain===F.domain)&&(!F.result||c.result===F.result)&&(!F.sev||c.severity===F.sev));
$('view').innerHTML='<div class="g"><div><label>Domain</label><select id="fd"><option value="">All</option>'+doms.map(x=>'<option value="'+x.split('|')[0]+'"'+(F.domain===x.split('|')[0]?' selected':'')+'>'+esc(x.replace('|',' '))+'</option>').join('')+'</select></div><div><label>Result</label><select id="fr"><option value="">All</option>'+['passed','gap','not_assessed','not_applicable'].map(x=>'<option'+(F.result===x?' selected':'')+'>'+x+'</option>').join('')+'</select></div><div><label>Severity</label><select id="fs"><option value="">All</option>'+['High','Medium','Low'].map(x=>'<option'+(F.sev===x?' selected':'')+'>'+x+'</option>').join('')+'</select></div></div><p class="note">'+rows.length+' controls. Open a row for the evidence.</p><div class="scr">'+rows.map(c=>'<details><summary>'+pill(c.result)+' <b>'+esc(c.control_id)+'</b> '+esc(c.title)+' <span class="'+c.severity+'">'+c.severity+'</span></summary><div class="note">'+
'<p><b>Observed:</b> '+esc(c.observed)+(c.denominator!=null?' ('+c.numerator+' of '+c.denominator+')':'')+'</p><p><b>Expected:</b> '+esc(c.expected)+'</p><p><b>Evidence type:</b> '+esc(c.evidence_type)+' · <b>Rule:</b> '+esc(c.rule)+' v'+esc(c.rule_version)+' · <b>Source:</b> '+esc(c.source_endpoint)+' · <b>Evidence ref:</b> '+esc(c.evidence_ref)+' · <b>At:</b> '+esc(c.timestamp)+' · <b>Window:</b> '+esc(c.collection_window)+'</p>'+
(c.impact?'<p><b>Business impact:</b> '+esc(c.impact)+'</p>':'')+'<p><b>Recommendation:</b> '+esc(c.recommendation)+'</p><p><b>Needs:</b> '+esc((c.prerequisites||[]).join(', '))+'</p><p><b>Limitations:</b> '+esc(c.limitations)+'</p>'+(c.items&&c.items.length?'<p><b>Affected ('+c.items_total+(c.items_total>c.items.length?', first '+c.items.length:'')+'):</b></p><pre>'+esc(c.items.map(x=>typeof x==='string'?x:JSON.stringify(x)).join('\n'))+'</pre>':'')+'<p><a href="'+esc(c.guidance)+'" target="_blank" rel="noopener">Microsoft guidance</a></p></div></details>').join('')+'</div>';
['fd','fr','fs'].forEach((i,n)=>$(i).onchange=()=>{F[['domain','result','sev'][n]]=$(i).value;VIEWS.controls()})},
subs(){if(!need())return;$('view').innerHTML='<p class="note">Built only from the directory attribute companyName. Nothing is guessed from names or domains. A device is attributed to the subsidiary of its primary user; shared or userless devices appear on their own row.</p><table><tr><th>Subsidiary</th><th>Users</th><th>Enabled members</th><th>Guests</th><th>MFA registered</th><th>Privileged</th><th>Devices</th><th>Non-compliant devices</th></tr>'+RUN.subsidiaries.map(s=>'<tr><td>'+esc(s.subsidiary)+'</td><td>'+s.users+'</td><td>'+s.enabled_members+'</td><td>'+s.guests+'</td><td>'+s.mfa_registered+' of '+s.mfa_checked+'</td><td>'+s.privileged+'</td><td>'+(s.devices||0)+'</td><td>'+(s.devices_noncompliant||0)+'</td></tr>').join('')+'</table>'},
access(){if(!need())return;const ids=['PRV-01','PRV-02','PRV-03','PRV-04','PRV-06','IDN-01','IDN-04','APP-01','WLI-03'];$('view').innerHTML='<p class="note">Role assignments and members of groups that hold privileged roles are included. Group-based access to SharePoint sites, Teams and apps is not expanded in this release.</p>'+RUN.checks.filter(c=>ids.includes(c.control_id)).map(c=>'<p>'+pill(c.result)+' <b>'+c.control_id+'</b> '+esc(c.observed)+'</p>').join('')},
lic(){if(!need())return;const ids=['LIC-01','LIC-02','LIC-03','LIC-04'];$('view').innerHTML=RUN.checks.filter(c=>ids.includes(c.control_id)).map(c=>'<p>'+pill(c.result)+' <b>'+c.control_id+'</b> '+esc(c.observed)+(c.items&&c.items.length?'<pre>'+esc(c.items.slice(0,40).map(x=>typeof x==='string'?x:JSON.stringify(x)).join('\n'))+'</pre>':'')+'</p>').join('')+'<p class="note">The Excel workbook contains the licensing worksheet.</p>'},
async plan(){if(!need())return;const p=await api('/ai/m365/plan?cid='+cid()+'&id='+RUN.id);$('view').innerHTML='<p class="note">Window comes from severity (High 30, Medium 60, Low 90 days). Owners and due dates are entered by people, never guessed.</p><div class="scr"><table><tr><th>Control</th><th>Severity</th><th>Window</th><th>Recommendation</th><th>Owner</th><th>Due</th><th>Status</th><th></th></tr>'+p.plan.map(x=>'<tr data-c="'+x.control_id+'"><td>'+x.control_id+' '+esc(x.title)+'</td><td class="'+x.severity+'">'+x.severity+'</td><td>'+x.window_days+'</td><td>'+esc(x.recommendation)+'</td><td><input class="o" value="'+esc(x.owner)+'"></td><td><input class="d" type="date" value="'+esc(x.due)+'"></td><td><select class="s">'+['open','in_progress','done','accepted_risk'].map(s=>'<option'+(x.status===s?' selected':'')+'>'+s+'</option>').join('')+'</select></td><td><button class="btn s sv">Save</button></td></tr>').join('')+'</table></div>';
document.querySelectorAll('.sv').forEach(b=>b.onclick=async()=>{const r=b.closest('tr');try{await api('/ai/m365/owner',{cid:cid(),control_id:r.dataset.c,owner:r.querySelector('.o').value,due:r.querySelector('.d').value,status:r.querySelector('.s').value});b.textContent='Saved'}catch(e){alert(e.message)}})},
async stmt(){const sc=C?C.statement_controls:[],a=C?C.statements:{};$('view').innerHTML='<div class="warn">These answers come from the customer and are not verified from the tenant. They are shown as customer stated, never as tested. Unanswered questions stay not assessed.</div>'+sc.map(x=>{const v=a[x.id]||{};return '<div class="card"><b>'+esc(x.id)+'</b> '+esc(x.title)+'<p class="note">Expected: '+esc(x.expected)+'</p><select id="s'+x.id+'">'+['unknown','yes','partial','no'].map(o=>'<option'+(v.answer===o?' selected':'')+'>'+o+'</option>').join('')+'</select><textarea id="n'+x.id+'" rows="2" placeholder="Evidence or document reference">'+esc(v.note||'')+'</textarea><button class="btn s" data-s="'+x.id+'">Save</button>'+(v.at?'<span class="note"> Saved '+esc(v.at.slice(0,16))+' by '+esc(v.by)+'</span>':'')+'</div>'}).join('');
document.querySelectorAll('[data-s]').forEach(b=>b.onclick=async()=>{const k=b.dataset.s;try{await api('/ai/m365/statement',{cid:cid(),control_id:k,answer:$('s'+k).value,note:$('n'+k).value});await pick();TAB='stmt';draw()}catch(e){alert(e.message)}})},
async tests(){const t=C?C.tests:{};const K={T1:'Authorised user on a compliant laptop opens the finance document',T2:'Same user on an unmanaged laptop is blocked or limited',T3:'Subsidiary B user without approved access, and a guest download, are denied or visible in audit'};$('view').innerHTML='<div class="warn">The tool never runs tests. Run each one yourself with the customer\'s written authorisation, then record what you did and saw. A result without evidence is refused.</div>'+Object.entries(K).map(([k,v])=>'<div class="card"><b>'+k+'</b> '+esc(v)+(t[k]?'<p class="note">Recorded '+esc(t[k].at.slice(0,16))+': <b>'+esc(t[k].outcome)+'</b> by '+esc(t[k].by)+'. '+esc(t[k].evidence)+'</p>':'<p class="note">Not run.</p>')+'<select id="o'+k+'"><option>as_expected</option><option>not_as_expected</option><option>not_run</option></select><textarea id="e'+k+'" rows="2" placeholder="What was done, with which account and device, and what was observed (including the audit event seen)"></textarea><button class="btn s" data-k="'+k+'">Record</button></div>').join('');
document.querySelectorAll('[data-k]').forEach(b=>b.onclick=async()=>{const k=b.dataset.k;try{await api('/ai/m365/test',{cid:cid(),test:k,outcome:$('o'+k).value,evidence:$('e'+k).value,window:''});await pick();TAB='tests';draw()}catch(e){alert(e.message)}})},
async hist(){const d=await api('/ai/m365/drift?cid='+cid());$('view').innerHTML=(C?'<table><tr><th>Started</th><th>Status</th><th>Assessed</th><th>Gaps</th><th>Rule set</th></tr>'+C.runs.map(r=>'<tr><td>'+esc((r.started||'').slice(0,16))+'</td><td>'+esc(r.status)+'</td><td>'+(r.summary&&r.summary.total?r.summary.total.assessed:'')+'</td><td>'+(r.summary&&r.summary.total?r.summary.total.gap:'')+'</td><td>'+esc(r.ruleset)+'</td></tr>').join('')+'</table>':'')+(d.available?'<h3>Changes since the previous run</h3><table>'+d.changes.map(x=>'<tr><td>'+x.control_id+' '+esc(x.title)+'</td><td>'+x.was+' → '+x.now+'</td></tr>').join('')+'</table>':'<p class="note">'+esc(d.note)+'</p>')},
async matrix(){const m=await api('/ai/m365/matrix');$('view').innerHTML='<p class="note">Least-privileged scopes per control. "verified" means checked against the Microsoft Learn page on '+esc(m.verified_on)+'; others must be re-checked before relying on them. Status "planned" controls are reported as not assessed.</p><div class="scr"><table><tr><th>Control</th><th>Status</th><th>Endpoint</th><th>Delegated</th><th>Application</th><th>Scopes</th><th>Roles</th><th>Consent</th><th>Licence</th><th>Verified</th><th>Limitations / fallback</th></tr>'+m.controls.map(c=>'<tr><td>'+c.id+' '+esc(c.title)+'</td><td>'+c.status+'</td><td>'+esc(c.endpoint)+'</td><td>'+c.delegated+'</td><td>'+c.application+'</td><td>'+esc(c.scopes.join(', '))+'</td><td>'+esc(c.roles.join(', '))+'</td><td>'+(c.admin_consent?'admin':'')+'</td><td>'+esc(c.licence)+'</td><td>'+(c.verified?'yes':'no')+'</td><td>'+esc(c.limitations+' Fallback: '+c.fallback)+'</td></tr>').join('')+'</table></div>'},
async audit(){const a=await api('/ai/m365/audit?cid='+cid());$('view').innerHTML='<table><tr><th>When</th><th>Who</th><th>Event</th><th>Detail</th></tr>'+a.audit.map(e=>'<tr><td>'+esc(e.at)+'</td><td>'+esc(e.actor)+'</td><td>'+esc(e.event)+'</td><td>'+esc(JSON.stringify(Object.fromEntries(Object.entries(e).filter(([k])=>!['at','actor','event'].includes(k)))))+'</td></tr>').join('')+'</table>'},
chat(){if(!need())return;$('view').innerHTML='<p class="note">Answers only from this customer\'s selected run and cites control ids. If evidence is missing it says so.</p><div id="cl"></div><input id="cq" placeholder="e.g. Which subsidiaries have admins without MFA?"><button class="btn" id="cs">Ask</button><button class="btn s" id="cn">New chat</button>';let H=[];$('cn').onclick=()=>{H=[];$('cl').innerHTML=''};$('cs').onclick=async()=>{const q=$('cq').value;if(!q)return;$('cl').innerHTML+='<p><b>You:</b> '+esc(q)+'</p>';$('cq').value='';try{const r=await api('/ai/m365/chat',{cid:cid(),id:RUN.id,q:q,history:H});H.push({role:'user',content:q},{role:'assistant',content:r.answer});$('cl').innerHTML+='<p><b>Assistant:</b> '+esc(r.answer).replace(/\n/g,'<br>')+'</p>'}catch(e){$('cl').innerHTML+='<p class="note">'+esc(e.message)+'</p>'}}}};
const act=(id,fn)=>$(id).onclick=async()=>{try{await fn()}catch(e){if(/sign.?in|expired|token/i.test(e.message)){ccReauth($('aout'),e.message)}else alert(e.message)}};
act('cadd',async()=>{await api('/ai/m365/customer',{name:$('cname').value});$('cname').value='';await load()});$('csel').onchange=pick;$('rsel').onchange=loadrun;
act('aset',async()=>{await api('/ai/m365/option',{cid:cid(),option:'A',tenant_id:$('atid').value});await pick()});
act('aready',async()=>{$('aout').textContent='';const r=await api('/ai/m365/ready?cid='+cid());$('aout').innerHTML=r.known?'Signed in as '+esc(r.identity)+'. Collectors without the needed permission will be reported as not assessed: '+r.collectors.filter(c=>c.present===false).map(c=>esc(c.collector)).join(', ')||'none':'The token does not list its permissions; run and read the collection health.'});
act('binv',async()=>{const r=await api('/ai/m365/invite',{cid:cid(),hours:+$('bhrs').value,expected_tenant:$('btid').value});$('bout').innerHTML='Send this link to the customer administrator (valid '+r.expires_hours+' h, single use): <input readonly value="'+esc(r.url)+'" onclick="this.select()">';await pick()});
act('cset',async()=>{await api('/ai/m365/connectapp',{cid:cid(),tenant_id:$('ctid').value,client_id:$('capp').value,secret:$('csec').value,expires:$('cexp').value});$('csec').value='';$('cout').textContent='Connected. The secret is stored encrypted and is not shown again.';await pick()});
act('run',async()=>{await api('/ai/m365/run',{cid:cid()});await pick()});act('cancel',async()=>{await api('/ai/m365/cancel',{cid:cid(),id:$('rsel').value});await pick()});act('resume',async()=>{await api('/ai/m365/run',{cid:cid(),resume:$('rsel').value});await pick()});
act('revoke',async()=>{if(confirm('Remove the stored credentials for this customer? Collected evidence is kept.')){await api('/ai/m365/revoke',{cid:cid()});await pick()}});
act('delev',async()=>{if(confirm('Permanently delete all collected evidence for this customer? This cannot be undone. Access is not affected.')){await api('/ai/m365/deleteevidence',{cid:cid()});await pick()}});
var DIRS=[];async function loadDirs(){try{const d=await api('/ai/waf/tenants');DIRS=d.tenants||[];$('adir').innerHTML=DIRS.length?DIRS.map(t=>'<option value="'+t.id+'">'+esc(t.name)+'</option>').join(''):'<option value="">None found</option>'}catch(e){$('adir').innerHTML='<option value="">'+esc(e.message)+'</option>';if(/sign.?in|expired|token/i.test(e.message)){const h=document.createElement('div');$('adir').parentNode.insertBefore(h,$('adir'));ccReauth(h,e.message)}}}
act('aadd',async()=>{const t=DIRS.filter(x=>x.id===$('adir').value);if(!t.length)throw new Error('Choose a directory first.');const r=await api('/ai/m365/directories',{tenants:t});await load();$('csel').value=r.added[0].id;await pick()});
act('aall',async()=>{if(!DIRS.length)throw new Error('No directories loaded.');const r=await api('/ai/m365/directories',{tenants:DIRS});await load();$('aout').textContent=r.added.filter(x=>x.new).length+' added, '+r.added.filter(x=>!x.new).length+' already present.'});
loadDirs();load().catch(e=>{$('setup').textContent=e.message});
</script></body></html>"""

CONNECT = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Connect Microsoft 365</title>
<style>body{margin:0;background:#f4f6fb;font:15px/1.5 Segoe UI,system-ui,sans-serif;color:#14213d}.b{max-width:640px;margin:40px auto;background:#fff;border-radius:14px;padding:28px;box-shadow:0 2px 14px #0001}h1{font-size:21px;margin:0 0 6px;color:#0a408b}
h3{margin:18px 0 4px;font-size:14px}ul{margin:4px 0;padding-left:20px}.btn{display:inline-block;background:#0a408b;color:#fff;border-radius:8px;padding:10px 18px;text-decoration:none;font-weight:600;margin-top:18px}.n{color:#5a6785;font-size:13px}</style></head><body><div class="b">%s</div></body></html>"""


def _connect_page(body):
    return (CONNECT % body).encode('utf-8')


def _disclosure_html(cust, tok):
    d = svc.disclosure(cust)
    li = lambda xs: ''.join('<li>%s</li>' % html.escape(x) for x in xs)
    return ('<h1>Connect Microsoft 365 for %s</h1><p>%s</p><h3>What will be read</h3><ul>%s</ul><h3>What will not happen</h3><ul>%s</ul><h3>Permissions requested (read-only)</h3><p class="n">%s</p>'
            '<p class="n">%s</p><a class="btn" href="/m365/start?t=%s">Connect Microsoft 365</a><p class="n">You will sign in on Microsoft\'s own page. A Global Administrator, or another role allowed to consent, must approve.</p>'
            % (html.escape(d['customer']), html.escape(d['purpose']), li(d['reads']), li(d['does_not']), html.escape(', '.join(d['permissions'])), html.escape(d['revoke']), urllib.parse.quote(tok)))


def install(handler_cls):
    if getattr(handler_cls, '_m365_installed', False):
        return
    real_get, real_post = handler_cls.do_GET, handler_cls.do_POST
    PUB = ('/m365-connect', '/m365/start', '/m365/callback')
    G = ('/m365-assessment', '/ai/m365/state', '/ai/m365/customer', '/ai/m365/run', '/ai/m365/matrix', '/ai/m365/xlsx', '/ai/m365/pdf', '/ai/m365/audit', '/ai/m365/drift', '/ai/m365/plan', '/ai/m365/ready')
    P = ('/ai/m365/customer', '/ai/m365/directories', '/ai/m365/option', '/ai/m365/invite', '/ai/m365/connectapp', '/ai/m365/run', '/ai/m365/cancel', '/ai/m365/revoke', '/ai/m365/deleteevidence', '/ai/m365/owner', '/ai/m365/statement', '/ai/m365/test', '/ai/m365/chat')

    def page(self, code, body):
        self.send_raw(code, body, 'text/html; charset=utf-8', 'no-store')

    def do_GET(self):
        path, _, qs = self.path.partition('?')
        q = urllib.parse.parse_qs(qs)
        a = lambda k: (q.get(k) or [''])[0]
        if path in PUB:
            try:
                if path == '/m365-connect':
                    r, why = st.check_invite(a('t'))
                    if not r:
                        return page(self, 400, _connect_page('<h1>Invitation</h1><p>%s</p>' % html.escape(why)))
                    return page(self, 200, _connect_page(_disclosure_html(st.get(r['cid']), a('t'))))
                if path == '/m365/start':
                    url = svc.start_connect(a('t'))
                    self.send_response(302); self.send_header('Location', url); self.send_header('Content-Length', '0'); self.send_header('Cache-Control', 'no-store'); self.end_headers(); return
                if path == '/m365/callback':
                    _cid, msg = svc.finish_connect({k: v[0] for k, v in q.items()})
                    return page(self, 200, _connect_page('<h1>Connected</h1><p>%s</p>' % html.escape(msg)))
            except Exception as e:
                return page(self, 400, _connect_page('<h1>Could not connect</h1><p>%s</p>' % html.escape(str(e)[:300])))
        if path not in G:
            return real_get(self)
        user = self._user()
        if not user:
            if path == '/m365-assessment':
                self.send_response(302); self.send_header('Location', '/'); self.send_header('Content-Length', '0'); self.end_headers(); return
            return self.send(401, {'error': 'Sign in first.'})
        try:
            if path == '/m365-assessment':
                try:
                    from partner_azure import NAV
                except Exception:
                    NAV = ''
                return self.send_raw(200, PAGE.replace('__CGNAV__', NAV).encode('utf-8'), 'text/html; charset=utf-8', 'no-store')
            if path == '/ai/m365/state':
                return self.send(200, {'setup': svc.setup_status(), 'customers': st.customers(), 'ruleset': __import__('m365_rules').RULESET_VERSION})
            if path == '/ai/m365/matrix':
                return self.send(200, {'controls': cat.CONTROLS, 'domains': cat.DOMAINS, 'verified_on': cat.VERIFIED_ON})
            cid = a('cid') or a('id')
            if path == '/ai/m365/customer':
                return self.send(200, {'customer': st.public(st.get(a('id'))), 'runs': st.runs(a('id')), 'tests': st.sidecar(a('id'), 'tests', {}), 'statements': st.sidecar(a('id'), 'statements', {}),
                                        'statement_controls': [{'id': c['id'], 'title': c['title'], 'expected': c['expected'], 'domain': c['domain_name']} for c in cat.CONTROLS if c.get('collector') == 'statement']})
            if path == '/ai/m365/audit':
                return self.send(200, {'audit': st.audit_log(a('cid'))})
            if path == '/ai/m365/drift':
                return self.send(200, svc.drift(a('cid')))
            if path == '/ai/m365/ready':
                return self.send(200, svc.readiness(svc.token_fn(st.get(a('cid')), user)()))
            run = st.get_run(a('cid'), a('id'))
            if path == '/ai/m365/run':
                return self.send(200, {k: v for k, v in run.items() if k != 'facts'})        # raw facts never go to the browser
            if path == '/ai/m365/plan':
                return self.send(200, {'plan': svc.plan(run, st.sidecar(a('cid'), 'remediation', {}))})
            data, ctype, name = ((svc.export_xlsx(a('cid'), a('id')), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'M365_assessment_%s.xlsx')
                                 if path == '/ai/m365/xlsx' else (svc.export_pdf(a('cid'), a('id')), 'application/pdf', 'M365_assessment_%s.pdf'))
            st.audit(a('cid'), user, 'export', kind=path.rsplit('/', 1)[1], run=a('id'))
            self.send_response(200); self.send_header('Content-Type', ctype); self.send_header('Content-Disposition', 'attachment; filename="%s"' % (name % a('id')))
            self.send_header('Content-Length', str(len(data))); self.end_headers(); self.wfile.write(data)
        except Exception as e:
            return self.send(400, {'error': str(e)[:300]})

    def do_POST(self):
        path = self.path.split('?', 1)[0]
        if path not in P:
            return real_post(self)
        o = self.headers.get('Origin')
        if o is not None and urllib.parse.urlparse(o).netloc != self.headers.get('Host'):
            return self.send(403, {'error': 'Invalid origin'})
        user = self._user()
        if not user:
            return self.send(401, {'error': 'Sign in first.'})
        try:
            size = int(self.headers.get('Content-Length', '0') or 0)
            p = json.loads(self.rfile.read(size) or b'{}') if 0 < size < 100_000 else {}
            g = lambda k: str(p.get(k) or '')
            if path == '/ai/m365/customer':
                return self.send(200, st.public(st.create(g('name'), user)))
            if path == '/ai/m365/directories':
                return self.send(200, {'added': svc.add_directories(user, p.get('tenants') or [])})
            cid = g('cid')
            st.get(cid)
            if path == '/ai/m365/option':
                return self.send(200, svc.set_option(cid, user, g('option'), g('tenant_id')))
            if path == '/ai/m365/invite':
                return self.send(200, svc.new_invitation(cid, user, int(p.get('hours') or 72), g('expected_tenant')))
            if path == '/ai/m365/connectapp':
                return self.send(200, svc.connect_app(cid, user, g('tenant_id'), g('client_id'), g('secret'), g('expires')))
            if path == '/ai/m365/run':
                if st.get(cid).get('option') == 'A':
                    svc.set_option(cid, user, 'A', st.get(cid).get('tenant_id', ''))
                return self.send(200, svc.start_run(cid, user, user, g('resume') or None))
            if path == '/ai/m365/cancel':
                return self.send(200, svc.cancel_run(cid, g('id'), user))
            if path == '/ai/m365/revoke':
                st.revoke_access(cid, user)
                return self.send(200, {'ok': True})
            if path == '/ai/m365/deleteevidence':
                st.delete_evidence(cid, user)
                return self.send(200, {'ok': True})
            if path == '/ai/m365/owner':
                return self.send(200, svc.set_owner(cid, user, g('control_id'), g('owner'), g('due'), g('status')))
            if path == '/ai/m365/statement':
                return self.send(200, svc.record_statement(cid, user, g('control_id'), g('answer'), g('note')))
            if path == '/ai/m365/test':
                return self.send(200, svc.record_test(cid, user, g('test'), g('outcome'), g('evidence'), g('window')))
            if path == '/ai/m365/chat':
                st.audit(cid, user, 'chat', run=g('id'))
                return self.send(200, {'answer': svc.chat(cid, g('id'), g('q'), p.get('history'))})
        except Exception as e:
            return self.send(400, {'error': str(e)[:300]})

    handler_cls.do_GET = do_GET
    handler_cls.do_POST = do_POST
    handler_cls._m365_installed = True
