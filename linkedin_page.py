"""Social Networking > LinkedIn page (served at /linkedin behind the app sign-in)."""

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>LinkedIn</title>
<style>
:root{--bg:#0a1120;--p:#0f1a2d;--p2:#142238;--line:#22314c;--t:#e8eef9;--m:#93a3bf;--a:#0a66c2}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--t);font:14px/1.5 "Segoe UI",Inter,system-ui,sans-serif}
.wrap{max-width:1100px;margin:0 auto;padding:20px 28px 60px}.card{background:var(--p);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin-bottom:16px}
h1{margin:0 0 6px;font-size:20px}h2{margin:0 0 10px;font-size:15px}label{display:block;color:var(--m);font-size:12.5px;margin:8px 0 3px}
input,textarea{width:100%;background:#0c1628;color:var(--t);border:1px solid #2a3b5b;border-radius:8px;padding:8px 10px;font:inherit}textarea{min-height:120px;resize:vertical}
input[type=checkbox]{width:auto;accent-color:var(--a)}button{background:var(--a);color:#fff;border:0;border-radius:9px;padding:8px 14px;font:600 13px inherit;cursor:pointer;margin:8px 8px 0 0}
button.s{background:transparent;border:1px solid #2a3b5b;color:var(--t)}.note{color:var(--m);font-size:12.5px}.err{color:#f87171;font-size:12.5px}.ok{color:#4ade80}
.post{background:var(--p2);border:1px solid var(--line);border-radius:10px;padding:12px;margin-top:12px}.post img{max-width:100%;max-height:300px;border-radius:8px;margin-top:8px}
.st{font-size:11.5px;border-radius:999px;padding:2px 9px;background:#253750}code{background:#0c1628;padding:2px 6px;border-radius:5px}
</style></head><body><div class="wrap">
<div class="card"><h1>LinkedIn</h1><p class="note">Type a topic. The app checks what is trending, writes the post and can make a picture. You read it, then press Publish. Nothing is posted without that press. Pictures and text only.</p>
<div id="status" class="note"></div></div>
<div class="card"><h2>1. Connect (one time)</h2>
<p class="note">Create an app at <b>linkedin.com/developers</b> (any Company Page), add the products <b>Share on LinkedIn</b> and <b>Sign In with LinkedIn using OpenID Connect</b>, and add this under Auth &gt; Authorized redirect URLs: <code id="redir"></code></p>
<label>Client ID</label><input id="cid" autocomplete="off"><label>Client Secret</label><input id="sec" type="password" autocomplete="off">
<button id="saveapp">Save to Key Vault</button><button id="signin" class="s">Sign in with LinkedIn</button><button id="disc" class="s">Disconnect</button><div class="err" id="cerr"></div></div>
<div class="card"><h2>2. Studio</h2><label>Topic</label><input id="topic" placeholder="agentic AI on Azure">
<label><input type="checkbox" id="pic"> Also make a picture (Azure image model, billed to Azure)</label>
<button id="go">Create draft</button><span class="note" id="busy"></span><div class="err" id="gerr"></div></div>
<div class="card"><h2>3. Drafts</h2><div id="posts"></div></div>
<script>
const $=s=>document.querySelector(s);
async function api(p,b){const r=await fetch('/linkedin/api/'+p,{method:b===undefined?'GET':'POST',headers:{'Content-Type':'application/json'},body:b===undefined?undefined:JSON.stringify(b)});let d={};try{d=await r.json()}catch(e){}if(!r.ok)throw new Error(d.error||'Failed');return d}
function el(t,x,c){const e=document.createElement(t);if(x!==undefined)e.textContent=x;if(c)e.className=c;return e}
async function load(){const s=await api('state');$('#redir').textContent=s.redirect;
 $('#status').textContent=(s.connected?'Connected as '+(s.name||'your profile')+(s.expires?' (sign-in valid until '+s.expires+')':''):'Not connected')+(s.vault?'':' | Key Vault is not configured on this app')+(s.ai?'':' | AI Foundry not configured');
 const box=$('#posts');box.replaceChildren();if(!s.posts.length)box.append(el('p','No drafts yet.','note'));
 for(const p of s.posts){const d=el('div','','post');d.append(el('span',p.status==='picture'?'making picture...':p.status,'st'));
  const t=el('textarea');t.value=p.text;t.disabled=p.status==='published';d.append(t);
  if(p.image_url){const i=el('img');i.src=p.image_url;d.append(i)}
  if(p.error)d.append(el('div',p.error,'err'));
  if(p.status!=='published'){const sv=el('button','Save edits','s');sv.onclick=async()=>{await api('edit',{id:p.id,text:t.value});load()};
   const pb=el('button','Publish to LinkedIn');pb.onclick=async()=>{if(!confirm('Publish this post to your LinkedIn profile now?'))return;pb.disabled=true;try{await api('edit',{id:p.id,text:t.value});await api('publish',{id:p.id});load()}catch(e){alert(e.message);pb.disabled=false}};
   const dl=el('button','Delete','s');dl.onclick=async()=>{await api('delete',{id:p.id});load()};d.append(sv,pb,dl)}
  else d.append(el('div','Published '+(p.published||''),'ok'));box.append(d)}
 if(s.posts.some(p=>p.status==='picture'))setTimeout(load,6000)}
$('#saveapp').onclick=async()=>{try{await api('app',{client_id:$('#cid').value,client_secret:$('#sec').value});$('#sec').value='';$('#cerr').textContent='Saved.';load()}catch(e){$('#cerr').textContent=e.message}};
$('#signin').onclick=async()=>{try{const r=await api('signin',{});location.href=r.url}catch(e){$('#cerr').textContent=e.message}};
$('#disc').onclick=async()=>{await api('disconnect',{});load()};
$('#go').onclick=async()=>{$('#gerr').textContent='';$('#busy').textContent='Writing...';try{await api('draft',{topic:$('#topic').value,picture:$('#pic').checked});load()}catch(e){$('#gerr').textContent=e.message}$('#busy').textContent=''};
load();
</script></div></body></html>"""
