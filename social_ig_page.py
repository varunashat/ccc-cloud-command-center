"""Social Networking > Instagram page (served at /social/instagram behind the app sign-in). One screen: Connect, Studio, Queue, Settings, Log."""

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Instagram</title>
<style>
:root{--bg:#0a1120;--p:#0f1a2d;--p2:#142238;--line:#22314c;--t:#e8eef9;--m:#93a3bf;--a:#e1306c}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--t);font:14px/1.5 "Segoe UI",Inter,system-ui,sans-serif}
.wrap{max-width:1300px;margin:0 auto;padding:20px 28px 60px}
.hero{background:var(--p);border:1px solid var(--line);border-left:3px solid var(--a);border-radius:10px;padding:16px 20px}.hero h1{margin:0;font-size:20px}.hero p{margin:6px 0 0;color:var(--m)}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0}.chip{font-size:12px;border:1px solid var(--line);border-radius:999px;padding:4px 11px;background:var(--p);color:var(--m)}.chip.ok{color:#4ade80;border-color:#1f5f3a}.chip.no{color:#fbbf24;border-color:#6b4e10}
.grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:16px;margin-bottom:16px}@media(max-width:1000px){.grid{grid-template-columns:1fr}}
.card{background:var(--p);border:1px solid var(--line);border-radius:10px;padding:14px 16px}.card h2{margin:0 0 10px;font-size:15px}
label{display:block;color:var(--m);font-size:12.5px;margin:8px 0 3px}
input,textarea,select{width:100%;background:#0c1628;color:var(--t);border:1px solid #2a3b5b;border-radius:8px;padding:8px 10px;font:inherit}textarea{min-height:70px;resize:vertical}
input[type=checkbox]{width:auto;accent-color:var(--a)}
button{background:var(--a);color:#fff;border:1px solid var(--a);border-radius:9px;padding:8px 14px;font:600 13px inherit;cursor:pointer;margin:8px 8px 0 0}button.s{background:transparent;border-color:#2f4268;color:var(--t)}button.d{background:transparent;border-color:#7f1d1d;color:#fca5a5}button:disabled{opacity:.45;cursor:not-allowed}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}.row>*{flex:1;min-width:120px}
.note{color:var(--m);font-size:12.5px}.warn{color:#fbbf24;font-size:12.5px}.err{color:#f87171;font-size:12.5px}
.posts{display:grid;grid-template-columns:repeat(auto-fill,minmax(310px,1fr));gap:14px}
.post{background:var(--p2);border:1px solid var(--line);border-radius:10px;padding:12px;display:flex;flex-direction:column;gap:6px}
.post img,.post video{width:100%;max-height:300px;object-fit:contain;background:#000;border-radius:8px}
.st{font-size:11.5px;border-radius:999px;padding:2px 9px;background:#253750;align-self:flex-start}.st.published{background:#14532d}.st.approved{background:#1e3a8a}.st.failed{background:#7f1d1d}.st.generating,.st.publishing{background:#713f12}
.log{max-height:240px;overflow:auto;font-size:12.5px}.log div{padding:3px 0;border-bottom:1px solid #1a2a44}
</style></head><body><div class="wrap">
<div class="hero"><h1>Instagram</h1><p>Account <b id="acct">not connected</b>. Posts start as drafts; you approve each one (or switch on autopilot) and it goes out at a random time inside your window.</p></div>
<div class="chips" id="chips"></div>
<div class="grid">
<div class="card"><h2>1. Connect</h2>
<p class="note">The user id and token are stored only in Azure Key Vault and are never shown again. Create them in the Meta app (Instagram API setup) yourself, then paste them here.</p>
<label>Instagram user id</label><input id="uid" inputmode="numeric" autocomplete="off">
<label>Long-lived access token</label><input id="tok" type="password" autocomplete="off">
<button id="conn">Save to Key Vault</button><button class="s" id="disc">Disconnect</button><div class="err" id="cerr"></div>
</div></div>
<div class="card"><h2>2. Studio</h2>
<label>What should the post be?</label><textarea id="ins" placeholder="Make something trending in AI. Or describe the picture you are uploading."></textarea>
<div class="row"><div><label>Upload photo or video (JPEG, PNG, HEIC, MP4, MOV)</label><input id="file" type="file" accept="image/jpeg,image/png,image/heic,image/heif,.heic,.heif,video/mp4,video/quicktime"></div></div>
<label><input type="checkbox" id="pvid"> Make an AI video from the uploaded photo (keeps that face; each clip starts from your photo)</label>
<label><input type="checkbox" id="consent"> The person in the photo is me, or an adult who agreed to this</label>
<label><input type="checkbox" id="vid"> Make an AI vertical video (real action clips from the Azure AI Foundry video model, optional voice-over; length from Settings; billed to Azure)</label>
<label><input type="checkbox" id="pic"> Make an AI picture (Azure image model; billed to Azure)</label>
<button id="go">Create draft</button><span class="note" id="busy"></span><div class="err" id="gerr"></div>
<p class="note">Trend notes come from a web search when your Foundry supports it; otherwise the model suggests ideas from its own knowledge and the draft says so.</p></div>
</div>
<div class="card" style="margin-bottom:16px"><h2>3. Settings</h2><div class="row">
<div><label>Mode</label><select id="mode"><option value="approve">Approve before posting</option><option value="auto">Autopilot (posts without asking)</option></select></div>
<div><label>Window (24h)</label><input id="win"></div><div><label>Timezone</label><input id="tz"></div>
<div><label>Max posts per day</label><input id="mpd" type="number" min="1" max="10"></div>
<div><label>AI video length (seconds, max 900 = 15 min)</label><input id="vsec" type="number" min="6" max="900"></div>
<div><label>Voice-over</label><select id="vo"><option value="1">On (Azure text-to-speech)</option><option value="0">Off (silent video)</option></select></div>
<div><label>Voice</label><select id="voice"><option>coral</option><option>alloy</option><option>ash</option><option>ballad</option><option>echo</option><option>fable</option><option>nova</option><option>onyx</option><option>sage</option><option>shimmer</option><option>verse</option></select></div>
<div><label>Max AI videos per day</label><input id="cap" type="number" min="0" max="20"></div></div>
<button id="save">Save settings</button><span class="note" id="spent"></span><div class="err" id="serr"></div></div>
<div class="card" style="margin-bottom:16px"><h2>4. Queue</h2><div class="posts" id="posts"></div></div>
<div class="card"><h2>Activity log</h2><div class="log" id="log"></div></div>
<script>
const $=s=>document.querySelector(s);
async function api(p,b){const r=await fetch('/social/api/'+p,{method:b===undefined?'GET':'POST',headers:{'Content-Type':'application/json'},body:b===undefined?undefined:JSON.stringify(b)});let d={};try{d=await r.json()}catch(e){}if(!r.ok)throw new Error(d.error||'Request failed');return d}
function el(t,txt,cls){const e=document.createElement(t);if(txt!==undefined)e.textContent=txt;if(cls)e.className=cls;return e}
function chip(t,ok){const c=el('span',t,'chip '+(ok?'ok':'no'));$('#chips').append(c)}
let timer,CFG={};
async function load(){const s=await api('state');CFG=s.config;
 $('#acct').textContent=s.settings.account?'@'+s.settings.account:'not connected';
 $('#chips').replaceChildren();chip('Key Vault '+(s.config.keyvault?'set':'not set'),s.config.keyvault);chip('Blob storage '+(s.config.storage?'set':'not set'),s.config.storage);chip('AI captions '+(s.config.ai?'ready':'not configured'),s.config.ai);chip('AI video (Azure) '+(s.config.video?'ready':'not ready'),!!s.config.video);chip('Photo to video (free) '+(s.config.ffmpeg?'ready':'needs ffmpeg'),s.config.ffmpeg);chip('Voice-over (Azure) '+(s.config.voice?'ready':'not set up'),!!s.config.voice);chip('Account '+(s.config.connected?'connected':'not connected'),s.config.connected);
 const st=s.settings;if(!document.activeElement||!['INPUT','SELECT'].includes(document.activeElement.tagName)){$('#mode').value=st.mode;$('#win').value=st.window;$('#tz').value=st.timezone;$('#mpd').value=st.max_per_day;$('#vsec').value=st.video_seconds||20;$('#vo').value=st.voiceover===false?'0':'1';$('#voice').value=st.voice||'coral';$('#cap').value=st.daily_video_cap}
 $('#spent').textContent='Estimated video spend so far: $'+s.spent_usd;
 const box=$('#posts');box.replaceChildren();if(!s.posts.length)box.append(el('p','No posts yet. Create a draft in the Studio.','note'));
 s.posts.forEach(p=>box.append(card(p)));
 const lg=$('#log');lg.replaceChildren();s.log.forEach(r=>lg.append(el('div',r.ts.replace('T',' ').slice(0,19)+'  '+r.kind+(r.post?' ['+r.post+']':'')+(r.cost_usd?'  ~$'+r.cost_usd:'')+(r.error?'  '+r.error:''))));
 clearTimeout(timer);if(s.posts.some(p=>['generating','publishing'].includes(p.status)))timer=setTimeout(load,8000)}
function card(p){const c=el('div','','post');
 if(p.media_urls[0]){if(p.kind==='reel'){const v=el('video');v.src=p.media_urls[0];v.controls=true;v.muted=true;c.append(v)}else{const i=el('img');i.src=p.media_urls[0];c.append(i)}}
 else c.append(el('p',p.status==='generating'?'Video is being generated...':'No media yet','note'));
 c.append(el('span',p.status+(p.status==='generating'&&p.progress?' · '+p.progress:''),'st '+p.status));
 const cap=el('textarea');cap.value=p.caption;c.append(cap);
 const tg=el('input');tg.value=p.hashtags.map(t=>'#'+t).join(' ');c.append(tg);
 if(p.idea)c.append(el('div','Idea: '+p.idea,'note'));
 if(p.scheduled_at)c.append(el('div','Scheduled: '+new Date(p.scheduled_at).toLocaleString('en-GB',{timeZone:$('#tz').value||'Asia/Dubai'}),'note'));
 if(p.published_id)c.append(el('div','Instagram media id '+p.published_id,'note'));
 if(p.error)c.append(el('div',p.error,'err'));
 if(p.cost_usd)c.append(el('div','Estimated cost $'+p.cost_usd,'note'));
 const row=el('div');
 const run=(label,cls,fn,disabled)=>{const b=el('button',label,cls);b.disabled=!!disabled;b.onclick=async()=>{b.disabled=true;try{await fn()}catch(e){alert(e.message)}load()};row.append(b)};
 const edited=()=>({id:p.id,caption:cap.value,hashtags:tg.value.split(/[\s,]+/).map(t=>t.replace(/^#/,'')).filter(Boolean)});
 run('Save text','s',()=>api('edit',edited()));
 if(p.kind==='image'&&p.media.length&&['draft','failed'].includes(p.status)){run('Make video from photo (free zoom)','s',()=>api('animate',{id:p.id,mode:'zoom'}));0}
 if(['draft','failed'].includes(p.status))run('Approve','',async()=>{await api('edit',edited());await api('approve',{id:p.id})},!p.media.length);
 if(['draft','approved','failed'].includes(p.status))run('Publish now','s',async()=>{if(confirm('Post this to Instagram now?')){await api('edit',edited());await api('publish-now',{id:p.id})}},!p.media.length);
 if(p.status!=='publishing')run('Delete','d',async()=>{if(confirm('Delete this post?'))await api('delete',{id:p.id})});
 c.append(row);return c}
$('#conn').onclick=async()=>{$('#cerr').textContent='';try{const r=await api('connect',{user_id:$('#uid').value,token:$('#tok').value});$('#tok').value='';$('#uid').value='';$('#cerr').textContent='';await load()}catch(e){$('#cerr').textContent=e.message}};
$('#disc').onclick=async()=>{if(confirm('Remove the stored Instagram credentials from Key Vault?')){try{await api('disconnect',{});await load()}catch(e){$('#cerr').textContent=e.message}}};
$('#save').onclick=async()=>{$('#serr').textContent='';try{await api('settings',{mode:$('#mode').value,window:$('#win').value,timezone:$('#tz').value,max_per_day:+$('#mpd').value,video_seconds:+$('#vsec').value,voiceover:$('#vo').value==='1',voice:$('#voice').value,daily_video_cap:+$('#cap').value});if($('#mode').value==='auto')alert('Autopilot is ON: new drafts are approved automatically and posted without asking.');await load()}catch(e){$('#serr').textContent=e.message}};
$('#go').onclick=async()=>{$('#gerr').textContent='';$('#go').disabled=true;$('#busy').textContent='Working...';try{const f=$('#file').files[0];
 if(f){const data=await new Promise((res,rej)=>{const r=new FileReader();r.onload=()=>res(/\.hei[cf]$/i.test(f.name)?'data:image/heic;base64,'+String(r.result).split(',')[1]:r.result);r.onerror=rej;r.readAsDataURL(f)});await api('upload',{data:data,instruction:$('#ins').value,video:$('#pvid').checked,consent:$('#consent').checked});$('#file').value=''}
 else await api('studio',{instruction:$('#ins').value,video:$('#vid').checked,picture:$('#pic').checked});
 $('#ins').value='';await load()}catch(e){$('#gerr').textContent=e.message}$('#go').disabled=false;$('#busy').textContent=''};
load().catch(e=>{$('#gerr').textContent=e.message});
</script></div></body></html>"""
