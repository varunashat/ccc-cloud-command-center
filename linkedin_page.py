"""Social Networking > LinkedIn page (served at /linkedin behind the app sign-in). Same layout as the Instagram page: Connect, Studio, Queue, Log."""

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>LinkedIn</title>
<style>
:root{--bg:#0a1120;--p:#0f1a2d;--p2:#142238;--line:#22314c;--t:#e8eef9;--m:#93a3bf;--a:#0a66c2}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--t);font:14px/1.5 "Segoe UI",Inter,system-ui,sans-serif}
.wrap{max-width:1300px;margin:0 auto;padding:20px 28px 60px}
.hero{background:var(--p);border:1px solid var(--line);border-left:3px solid var(--a);border-radius:10px;padding:16px 20px}.hero h1{margin:0;font-size:20px}.hero p{margin:6px 0 0;color:var(--m)}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0}.chip{font-size:12px;border:1px solid var(--line);border-radius:999px;padding:4px 11px;background:var(--p);color:var(--m)}.chip.ok{color:#4ade80;border-color:#14532d}
.grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:16px;margin-bottom:16px}@media(max-width:1000px){.grid{grid-template-columns:1fr}}
.card{background:var(--p);border:1px solid var(--line);border-radius:10px;padding:14px 16px}.card h2{margin:0 0 10px;font-size:15px}
label{display:block;color:var(--m);font-size:12.5px;margin:8px 0 3px}
input,textarea{width:100%;background:#0c1628;color:var(--t);border:1px solid #2a3b5b;border-radius:8px;padding:8px 10px;font:inherit}textarea{min-height:90px;resize:vertical}
input[type=checkbox]{width:auto;accent-color:var(--a)}
button{background:var(--a);color:#fff;border:1px solid var(--a);border-radius:9px;padding:8px 14px;font:600 13px inherit;cursor:pointer;margin:8px 8px 0 0}button.s{background:transparent;border-color:#2a3b5b;color:var(--t)}button:disabled{opacity:.5}
.note{color:var(--m);font-size:12.5px}.err{color:#f87171;font-size:12.5px}.ok{color:#4ade80;font-size:12.5px}code{background:#0c1628;padding:2px 6px;border-radius:5px}
.posts{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:14px}
.post{background:var(--p2);border:1px solid var(--line);border-radius:10px;padding:12px;display:flex;flex-direction:column;gap:6px}.post img{width:100%;max-height:260px;object-fit:contain;background:#000;border-radius:8px}
.post textarea{min-height:170px}.st{font-size:11.5px;border-radius:999px;padding:2px 9px;background:#253750;align-self:flex-start}.st.published{background:#14532d}
.log{max-height:220px;overflow:auto;font-size:12.5px}.log div{padding:3px 0;border-bottom:1px solid #1a2a44}
details summary{cursor:pointer;color:var(--m);font-size:12.5px}
</style></head><body><div class="wrap">
<div class="hero"><h1>LinkedIn</h1><p>Profile <b id="acct">not connected</b>. Type a topic or upload a photo. The app checks what is trending, writes the post and can make a picture. Posts start as drafts and go out only when you press Publish.</p>
<div class="chips" id="chips"></div></div>
<div class="grid">
<div class="card"><h2>1. Connect</h2><div id="connbox"></div>
<details id="setup"><summary>One-time setup with your LinkedIn developer app</summary>
<p class="note">At <b>linkedin.com/developers</b> create an app, add the products <b>Share on LinkedIn</b> and <b>Sign In with LinkedIn using OpenID Connect</b>, and under Auth add this redirect URL: <code id="redir"></code></p>
<label>Client ID</label><input id="cid" autocomplete="off"><label>Client Secret</label><input id="sec" type="password" autocomplete="off">
<button id="saveapp">Save to Key Vault</button></details>
<button id="signin">Sign in with LinkedIn</button><button class="s" id="disc">Disconnect</button><div class="err" id="cerr"></div></div>
<div class="card"><h2>2. Studio</h2>
<label>What should the post be about?</label><textarea id="topic" placeholder="Something trending in agentic AI on Azure. Or describe the photo you are uploading."></textarea>
<label>Upload a photo (JPEG, PNG, HEIC)</label><input id="file" type="file" accept="image/jpeg,image/png,image/heic,image/heif,.heic,.heif">
<label><input type="checkbox" id="pic"> Make an AI picture for the post (Azure image model; billed to Azure)</label>
<button id="go">Create draft</button><span class="note" id="busy"></span><div class="err" id="gerr"></div>
<p class="note">Trend notes come from a web search when your Foundry supports it; the draft says if they were used. Pictures and text only; video posts are not supported.</p></div>
</div>
<div class="card" style="margin-bottom:16px"><h2>3. Queue</h2><div class="posts" id="posts"></div></div>
<div class="card"><h2>Activity log</h2><div class="log" id="log"></div></div>
<script>
const $=s=>document.querySelector(s);
async function api(p,b){const r=await fetch('/linkedin/api/'+p,{method:b===undefined?'GET':'POST',headers:{'Content-Type':'application/json'},body:b===undefined?undefined:JSON.stringify(b)});let d={};try{d=await r.json()}catch(e){}if(!r.ok)throw new Error(d.error||'Failed');return d}
function el(t,x,c){const e=document.createElement(t);if(x!==undefined)e.textContent=x;if(c)e.className=c;return e}
function chip(t,ok){$('#chips').append(el('span',t,'chip '+(ok?'ok':'')))}
async function load(){const s=await api('state');$('#redir').textContent=s.redirect;$('#acct').textContent=s.connected?(s.name||'connected'):'not connected';
 $('#chips').replaceChildren();chip('Key Vault '+(s.vault?'ready':'missing'),s.vault);chip('LinkedIn app '+(s.app_saved?'saved':'not saved'),s.app_saved);chip(s.connected?'Signed in until '+(s.expires||'?'):'Not signed in',s.connected);chip('AI Foundry '+(s.ai?'ready':'missing'),s.ai);chip('Image model '+(s.image_ready?'ready':'missing'),s.image_ready);
 $('#connbox').replaceChildren(el('p',s.connected?'Connected. LinkedIn sign-ins last about 60 days; press Sign in again when it expires.':(s.app_saved?'App saved. Press Sign in with LinkedIn and approve it.':'First time only: open the one-time setup below, paste the Client ID and Secret, then sign in.'),'note'));
 $('#setup').open=!s.app_saved;$('#signin').hidden=!s.app_saved;$('#disc').hidden=!s.connected;
 const box=$('#posts');box.replaceChildren();if(!s.posts.length)box.append(el('p','No drafts yet.','note'));
 for(const p of s.posts){const d=el('div','','post');d.append(el('span',p.status==='picture'?'making picture...':p.status,'st'+(p.status==='published'?' published':'')));
  const t=el('textarea');t.value=p.text;t.disabled=p.status==='published';d.append(t);
  if(p.image_url){const i=el('img');i.src=p.image_url;d.append(i)}
  d.append(el('div',(p.trend_used?'Trend notes used. ':'No live trend notes. ')+(p.own_photo?'Your photo.':''),'note'));
  if(p.error)d.append(el('div',p.error,'err'));
  if(p.status!=='published'){const sv=el('button','Save edits','s');sv.onclick=async()=>{await api('edit',{id:p.id,text:t.value});load()};
   const pb=el('button','Publish to LinkedIn');pb.onclick=async()=>{if(!confirm('Publish this post to your LinkedIn profile now?'))return;pb.disabled=true;try{await api('edit',{id:p.id,text:t.value});await api('publish',{id:p.id});load()}catch(e){alert(e.message);pb.disabled=false}};
   const dl=el('button','Delete','s');dl.onclick=async()=>{await api('delete',{id:p.id});load()};d.append(sv,pb,dl)}
  else d.append(el('div','Published '+(p.published||''),'ok'));box.append(d)}
 const lg=$('#log');lg.replaceChildren();for(const e of s.log||[])lg.append(el('div',e.t.replace('T',' ').slice(0,16)+'  '+e.kind+(e.error?'  '+e.error:'')));
 if(s.posts.some(p=>p.status==='picture'))setTimeout(load,6000)}
$('#saveapp').onclick=async()=>{try{await api('app',{client_id:$('#cid').value,client_secret:$('#sec').value});$('#sec').value='';$('#cerr').textContent='Saved.';load()}catch(e){$('#cerr').textContent=e.message}};
$('#signin').onclick=async()=>{try{const r=await api('signin',{});location.href=r.url}catch(e){$('#cerr').textContent=e.message}};
$('#disc').onclick=async()=>{await api('disconnect',{});load()};
function readFile(f){return new Promise((res,rej)=>{const r=new FileReader();r.onload=()=>{let d=r.result;if(/\.hei[cf]$/i.test(f.name)&&!/^data:image\/hei/.test(d))d=d.replace(/^data:[^;]*;/,'data:image/heic;');res(d)};r.onerror=rej;r.readAsDataURL(f)})}
$('#go').onclick=async()=>{$('#gerr').textContent='';$('#go').disabled=true;$('#busy').textContent='Writing...';try{const f=$('#file').files[0];const photo=f?await readFile(f):undefined;await api('draft',{topic:$('#topic').value,photo,picture:$('#pic').checked});$('#file').value='';load()}catch(e){$('#gerr').textContent=e.message}$('#busy').textContent='';$('#go').disabled=false};
load();
</script></div></body></html>"""
