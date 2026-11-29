PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AI Foundry Studio</title>
<style>
:root{--bg:#0a1120;--p:#0f1a2d;--p2:#142238;--line:#22314c;--t:#e8eef9;--m:#93a3bf;--a:#3b82f6}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--t);font:14px/1.5 "Segoe UI",Inter,system-ui,sans-serif}
.wrap{max-width:1300px;margin:0 auto;padding:20px 28px 60px}
.hero{background:var(--p);border:1px solid var(--line);border-left:3px solid var(--a);border-radius:10px;padding:16px 20px}.hero h1{margin:0;font-size:20px}.hero p{margin:6px 0 0;color:var(--m)}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0}.chip{font-size:12px;border:1px solid var(--line);border-radius:999px;padding:4px 11px;background:var(--p);color:var(--m)}.chip.ok{color:#4ade80;border-color:#1f5f3a}.chip.no{color:#fbbf24;border-color:#6b4e10}
.grid{display:grid;grid-template-columns:minmax(0,1fr) 360px;gap:16px}@media(max-width:1100px){.grid{grid-template-columns:1fr}}
.card{background:var(--p);border:1px solid var(--line);border-radius:10px;padding:14px 16px}.card h2{margin:0 0 10px;font-size:15px}
#log{height:52vh;min-height:320px;overflow:auto;display:flex;flex-direction:column;gap:12px;padding:4px 2px}
.m{max-width:86%;padding:10px 13px;border-radius:12px;white-space:pre-wrap;word-wrap:break-word;line-height:1.5}.m.u{align-self:flex-end;background:#1d4ed8;color:#fff}.m.a{align-self:flex-start;background:var(--p2);border:1px solid var(--line)}.m.s{align-self:center;color:var(--m);font-size:12.5px}
.m img{max-width:150px;max-height:110px;border-radius:8px;margin:6px 6px 0 0;display:inline-block}
.bar{display:flex;gap:8px;align-items:flex-end;margin-top:12px}textarea{flex:1;min-height:52px;max-height:160px;resize:vertical;background:#0c1628;color:var(--t);border:1px solid #2a3b5b;border-radius:10px;padding:10px 12px;font:inherit}
button,.btn{background:#3b82f6;color:#fff;border:1px solid #3b82f6;border-radius:9px;padding:9px 14px;font:600 13.5px inherit;cursor:pointer}button.s{background:transparent;border-color:#2f4268;color:var(--t)}button:disabled{opacity:.45;cursor:not-allowed}
button.rec{background:#dc2626;border-color:#dc2626}
.opts{display:flex;flex-wrap:wrap;gap:14px;align-items:center;margin-top:10px;color:var(--m);font-size:13px}select,input[type=checkbox]{accent-color:#3b82f6}select{background:#0c1628;color:var(--t);border:1px solid #2a3b5b;border-radius:8px;padding:6px 8px}
.att{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}.att span{background:var(--p2);border:1px solid var(--line);border-radius:8px;padding:3px 8px;font-size:12px}.att b{cursor:pointer;margin-left:6px;color:#f87171}
.steps{max-height:36vh;overflow:auto;font-size:12.5px}.steps div{padding:6px 0;border-bottom:1px solid #1a2a44}.steps code{color:#93c5fd}
.note{color:var(--m);font-size:12.5px}.warn{color:#fbbf24;font-size:12.5px}a{color:#60a5fa}
.m,#brun,.steps{user-select:text;-webkit-user-select:text;cursor:text}#brun{white-space:pre-wrap;word-break:break-word}
.mode{display:none}.mode.on{display:block}
</style></head><body><div class="wrap">
<div class="hero"><h1>AI Foundry Studio</h1><p>Chat with your Azure AI Foundry model using text, pictures, video and voice, and get the answer as text or spoken audio. Switch on Browser automation to hand a task to an Azure cloud browser that can search, compare prices, fill forms and work in portals.</p></div>
<div class="chips" id="chips"></div>
<div class="grid">
<div class="card"><h2>Conversation</h2><div id="log"><div class="m s">Ask anything, attach a picture or a short video, or press the microphone and speak.</div></div>
<div class="att" id="att"></div>
<div class="bar"><textarea id="q" placeholder="Type a message, or describe a browser task. Ctrl+V pastes a screenshot or image straight in."></textarea>
<div style="display:flex;flex-direction:column;gap:6px"><button id="send">Send</button><button class="s" id="mic" title="Speak">Mic</button></div></div>
<div class="opts"><button class="s" id="addimg">Add image</button><button class="s" id="addvid">Add video</button>
<label><input type="checkbox" id="speak"> Read answers aloud</label>
<label>Mode <select id="mode"><option value="chat">Chat</option><option value="browser">Browser automation (Azure cloud browser)</option></select></label>
<button class="s" id="clr">New conversation</button><button class="s" id="cpall">Copy conversation</button></div>
<div class="mode" id="bmode"><div class="warn" style="margin-top:10px">The browser agent acts on real websites. It will not type passwords, codes or card numbers, and it stops to ask before buying, booking, sending or deleting. You sign in yourself through the live view link when it asks.</div>
<label style="display:block;margin-top:6px"><input type="checkbox" id="auth"> I authorise the agent to browse and act for me on this task.</label></div>
<input type="file" id="fimg" accept="image/*" multiple hidden><input type="file" id="fvid" accept="video/*" hidden></div>
<div class="card"><h2>Foundry models</h2><div class="note">Search and deploy models (for example Grok) straight through Azure, with your own sign-in. No portal browsing needed.</div>
<div style="display:flex;gap:6px;margin-top:8px"><input id="mq" value="grok" style="flex:1" placeholder="Model name, e.g. grok"><button class="s" id="msearch">Search</button><button class="s" id="mlist">My deployments</button></div>
<div id="mout" class="note" style="margin-top:8px"></div></div>
<div class="card"><h2>Browser run</h2><div id="brun" class="note">No browser task yet. Choose Browser automation mode and describe the task, for example: open the Azure pricing calculator and price a D4s v5 VM in UAE North.</div>
<div class="steps" id="steps"></div><div style="margin-top:8px"><button class="s" id="cprun">Copy run details</button></div><div id="live" style="margin-top:8px"></div><div style="margin-top:8px"><button class="s" id="stop" hidden>Stop task</button></div>
<hr style="border:0;border-top:1px solid var(--line);margin:14px 0"><div class="note">Not connected yet? The step-by-step setup guide (with screenshots) is in the project documentation: Playwright workspace, Foundry connection, then two settings on this app.</div></div>
</div></div>
<script>
(function(){var $=function(i){return document.getElementById(i)},cfg={},msgs=[],pend=[],busy=false,run=null,poll=null;
var KEY='ccc_studio_v1',lastRun=null;
function save(){try{localStorage.setItem(KEY,JSON.stringify(msgs.slice(-60).map(function(m){return{role:m.role,text:String(m.text||'').slice(0,6000)}})))}catch(e){}}
function restore(){try{var a=JSON.parse(localStorage.getItem(KEY)||'[]');if(a.length){msgs=a;$('log').textContent='';add('s','Session restored: '+a.length+' earlier messages are remembered, including browser runs and errors. Press New conversation to start clean.');a.forEach(function(m){add(m.role==='assistant'?'a':'u',m.text)})}}catch(e){}}
function copyText(t,btn){var done=function(){var o=btn.textContent;btn.textContent='Copied';setTimeout(function(){btn.textContent=o},1500)};function fb(){var a=document.createElement('textarea');a.value=t;document.body.appendChild(a);a.select();try{document.execCommand('copy');done()}catch(e){}a.remove()}if(navigator.clipboard&&window.isSecureContext)navigator.clipboard.writeText(t).then(done,fb);else fb()}
function noteOf(s){var st=(s.steps||[]).slice(-25).map(function(x){return x.action+' '+String(x.args).slice(0,120)}).join('; ');return '[Browser run '+s.status+'. Task: '+String(s.task||'').slice(0,300)+'. Steps so far: '+(st||'none')+'.'+(s.error?' Error: '+s.error:'')+']'}
function chip(t,ok){var s=document.createElement('span');s.className='chip '+(ok?'ok':'no');s.textContent=t;$('chips').appendChild(s)}
fetch('/ai/studio/config').then(function(r){return r.json()}).then(function(c){cfg=c;$('chips').textContent='';chip('Model: '+(c.vision_deployment||'not set'),c.configured);chip('Images and video (frames)',c.configured);chip('Voice in: '+(c.transcribe?'Foundry speech':'browser microphone'),true);chip('Voice out: '+(c.tts?'Foundry speech':'browser voice'),true);chip('Browser automation: '+(c.browser?'connected':'not connected'),c.browser)}).catch(function(){});
function add(cls,text,imgs){var d=document.createElement('div');d.className='m '+cls;d.textContent=text;(imgs||[]).forEach(function(u){var i=document.createElement('img');i.src=u;d.appendChild(i)});$('log').appendChild(d);$('log').scrollTop=1e9;return d}
function post(p,b){return fetch(p,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)}).then(function(r){return r.json().then(function(j){if(!r.ok)throw new Error(j.error||('HTTP '+r.status));return j})})}
function showAtt(){var a=$('att');a.textContent='';pend.forEach(function(x,i){var s=document.createElement('span');s.textContent=x.label;var b=document.createElement('b');b.textContent='x';b.onclick=function(){pend.splice(i,1);showAtt()};s.appendChild(b);a.appendChild(s)})}
function shrink(file,max){return new Promise(function(res,rej){var u=URL.createObjectURL(file),i=new Image();i.onload=function(){var k=Math.min(1,max/Math.max(i.width,i.height)),c=document.createElement('canvas');c.width=Math.round(i.width*k);c.height=Math.round(i.height*k);c.getContext('2d').drawImage(i,0,0,c.width,c.height);URL.revokeObjectURL(u);res(c.toDataURL('image/jpeg',.82))};i.onerror=function(){rej(new Error('Cannot read image'))};i.src=u})}
$('addimg').onclick=function(){$('fimg').click()};$('addvid').onclick=function(){$('fvid').click()};
$('fimg').onchange=function(){Array.prototype.forEach.call(this.files,function(f){shrink(f,1568).then(function(d){pend.push({label:'Image: '+f.name.slice(0,24),images:[d]});showAtt()}).catch(function(e){add('s',e.message)})});this.value=''};
$('fvid').onchange=function(){var f=this.files[0];this.value='';if(!f)return;var v=document.createElement('video');v.muted=true;v.preload='auto';v.src=URL.createObjectURL(f);add('s','Reading video frames...');
 v.onloadedmetadata=function(){var n=Math.min(8,Math.max(2,Math.ceil(v.duration/4))),fr=[],i=0;function next(){if(i>=n){URL.revokeObjectURL(v.src);pend.push({label:'Video: '+f.name.slice(0,22)+' ('+fr.length+' frames)',images:fr,video:true});showAtt();add('s','Video added as '+fr.length+' frames. Sound is not analysed; speak or type what it says.');return}v.currentTime=Math.min(v.duration-.05,(i+.5)*v.duration/n)}
 v.onseeked=function(){var k=Math.min(1,896/Math.max(v.videoWidth,v.videoHeight)),c=document.createElement('canvas');c.width=Math.round(v.videoWidth*k);c.height=Math.round(v.videoHeight*k);c.getContext('2d').drawImage(v,0,0,c.width,c.height);fr.push(c.toDataURL('image/jpeg',.78));i++;next()};next()};v.onerror=function(){add('s','Could not read that video in this browser.')}};
function say(t){if(!$('speak').checked||!t)return;if(cfg.tts){post('/ai/studio/speak',{text:t}).then(function(r){new Audio('data:'+r.mime+';base64,'+r.audio).play()}).catch(function(){browserSay(t)})}else browserSay(t)}
function browserSay(t){try{speechSynthesis.cancel();var u=new SpeechSynthesisUtterance(t.slice(0,1500));speechSynthesis.speak(u)}catch(e){}}
var rec=null,chunks=[],sr=null;
$('mic').onclick=function(){var b=$('mic');
 if(rec||sr){if(rec)rec.stop();if(sr)sr.stop();return}
 if(cfg.transcribe&&navigator.mediaDevices){navigator.mediaDevices.getUserMedia({audio:true}).then(function(s){rec=new MediaRecorder(s);chunks=[];rec.ondataavailable=function(e){chunks.push(e.data)};rec.onstop=function(){s.getTracks().forEach(function(t){t.stop()});var m=rec.mimeType;rec=null;b.className='s';b.textContent='Mic';var bl=new Blob(chunks,{type:m}),fr=new FileReader();fr.onload=function(){post('/ai/studio/transcribe',{audio:fr.result.split(',')[1],mime:m}).then(function(r){$('q').value=($('q').value+' '+r.text).trim()}).catch(function(e){add('s',e.message)})};fr.readAsDataURL(bl)};rec.start();b.className='rec';b.textContent='Stop'}).catch(function(){add('s','Microphone access was refused.')});return}
 var SR=window.SpeechRecognition||window.webkitSpeechRecognition;if(!SR){add('s','This browser has no speech input. Use Chrome or Edge, or ask the admin to set up Foundry speech.');return}
 sr=new SR();sr.lang='en-US';sr.interimResults=true;sr.continuous=true;var base=$('q').value;sr.onresult=function(e){var t='';for(var i=0;i<e.results.length;i++)t+=e.results[i][0].transcript;$('q').value=(base+' '+t).trim()};sr.onend=function(){sr=null;b.className='s';b.textContent='Mic'};sr.onerror=function(){};sr.start();b.className='rec';b.textContent='Stop'};
$('mode').onchange=function(){$('bmode').className='mode'+(this.value==='browser'?' on':'')};
$('clr').onclick=function(){msgs=[];pend=[];showAtt();save();$('log').textContent='';add('s','New conversation.')};
$('cpall').onclick=function(){copyText(msgs.map(function(m){return(m.role==='assistant'?'Assistant: ':'Person: ')+m.text}).join('\n\n'),this)};
$('cprun').onclick=function(){copyText($('brun').textContent+'\n'+Array.prototype.map.call($('steps').children,function(d){return d.textContent}).join('\n'),this)};
function send(){if(busy)return;var q=$('q').value.trim();if(!q&&!pend.length)return;
 if($('mode').value==='browser'){if(!q)return;startBrowser(q);return}
 var imgs=[];pend.forEach(function(x){imgs=imgs.concat(x.images)});var m={role:'user',text:q,images:imgs};msgs.push(m);save();add('u',q||'(attachment)',imgs);$('q').value='';pend=[];showAtt();busy=true;$('send').disabled=true;var w=add('a','Thinking...');
 post('/ai/studio/chat',{messages:msgs.map(function(x,i){return i<msgs.length-1?{role:x.role,text:x.text}:x})}).then(function(r){w.textContent=r.answer;msgs.push({role:'assistant',text:r.answer});save();say(r.answer)}).catch(function(e){w.textContent=e.message;msgs.pop();save()}).finally(function(){busy=false;$('send').disabled=false});}
$('send').onclick=send;$('q').addEventListener('keydown',function(e){if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();send()}});
function startBrowser(task){if(!$('auth').checked){add('s','Tick the authorisation box first.');return}
 var imgs=[];pend.forEach(function(x){imgs=imgs.concat(x.images)});var hist=msgs.map(function(x){return{role:x.role,text:x.text}});
 msgs.push({role:'user',text:task});save();add('u',task,imgs);$('q').value='';pend=[];showAtt();
 post('/ai/studio/browser/start',{task:task,authorised:true,history:hist,images:imgs}).then(function(r){run=r.id;seen=0;$('stop').hidden=false;$('steps').textContent='';$('brun').textContent='Running...';add('s','Browser task started with your whole session as memory. Progress shows on the right.');if(poll)clearInterval(poll);poll=setInterval(tick,2500);tick()}).catch(function(e){add('s',e.message);msgs.pop();save()})}
var seen=0;function tick(){if(!run)return;fetch('/ai/studio/browser/state?id='+run).then(function(r){return r.json()}).then(function(s){lastRun=s;$('brun').textContent='Status: '+s.status+(s.error?' - '+s.error:'');var st=$('steps');st.textContent='';s.steps.forEach(function(x){var d=document.createElement('div');var c=document.createElement('code');c.textContent=x.action;d.appendChild(c);d.appendChild(document.createTextNode(' '+x.args));st.appendChild(d)});
 if(s.live_view&&s.status==='running'&&$('live').getAttribute('data-u')!==s.live_view){$('live').setAttribute('data-u',s.live_view);$('live').textContent='';var a=document.createElement('a');a.href=s.live_view;a.target='_blank';a.rel='noopener';a.textContent='Open live view (watch or sign in yourself)';$('live').appendChild(a);var n=document.createElement('div');n.className='note';n.textContent='Valid only while the task shows Running. The agent now waits here while you sign in.';$('live').appendChild(n)}
 while(seen<s.messages.length){add('a',s.messages[seen]);msgs.push({role:'assistant',text:s.messages[seen]});say(s.messages[seen]);seen++}
 if(s.status!=='running'){msgs.push({role:'assistant',text:noteOf(s)});save();clearInterval(poll);$('stop').hidden=true;run=null;seen=0;$('live').removeAttribute('data-u');$('live').textContent=s.live_view?'The browser session has ended, so its live view link no longer works. Send your next instruction and a new session starts with everything remembered.':''}})}
function addFiles(files){Array.prototype.forEach.call(files,function(f){if(/^image\//.test(f.type)){shrink(f,1568).then(function(d){pend.push({label:'Image: '+((f.name&&f.name!=='image.png')?f.name:'pasted').slice(0,24),images:[d]});showAtt()}).catch(function(e){add('s',e.message)})}else if(/^text\/|json|csv/.test(f.type)||/\.(txt|log|csv|json|md)$/i.test(f.name)){f.text().then(function(t){$('q').value=($('q').value+'\n'+t.slice(0,20000)).trim()})}else add('s','Cannot attach '+f.name+'. Images and text files work.')})}
document.addEventListener('paste',function(e){var d=e.clipboardData;if(!d||!d.files||!d.files.length||d.getData('text'))return;e.preventDefault();addFiles(d.files)});
Array.prototype.forEach.call(document.querySelectorAll('.card'),function(c){c.addEventListener('dragover',function(e){e.preventDefault()});c.addEventListener('drop',function(e){if(e.dataTransfer&&e.dataTransfer.files.length){e.preventDefault();addFiles(e.dataTransfer.files)}})});
restore();

function mrow(t){var d=document.createElement('div');d.style.cssText='padding:6px 0;border-bottom:1px solid var(--line)';d.appendChild(document.createTextNode(t));return d}
function mshow(msg){$('mout').textContent=msg}
function mdeploy(m,sku){var nm=prompt('Deployment name',String(m.name).replace(/[^A-Za-z0-9._-]/g,'-'));if(!nm)return;
 if(!confirm('Deploy '+m.name+' '+m.version+' ('+sku.name+') as "'+nm+'"? This can incur Azure cost.'))return;mshow('Deploying '+nm+'...');
 post('/ai/studio/models/deploy',{name:nm,model:m.name,format:m.format,version:m.version,sku:sku.name,capacity:sku.default||0,confirm:true}).then(function(r){mshow(r.name+': '+r.state+'. '+r.next)}).catch(function(e){mshow(e.message)})}
$('msearch').onclick=function(){mshow('Searching...');post('/ai/studio/models/search',{query:$('mq').value}).then(function(r){var o=$('mout');o.textContent='';if(!r.models.length){mshow('No model matches on '+r.account+'. Try another word.');return}
 o.appendChild(mrow(r.total+' model(s) on '+r.account));r.models.forEach(function(m){var d=mrow(m.format+' / '+m.name+' '+m.version+' ');m.skus.forEach(function(k){var b=document.createElement('button');b.className='s';b.textContent='Deploy '+k.name;b.style.marginLeft='6px';b.onclick=function(){mdeploy(m,k)};d.appendChild(b)});o.appendChild(d)})}).catch(function(e){mshow(e.message)})};
$('mlist').onclick=function(){mshow('Loading...');post('/ai/studio/models/list',{}).then(function(r){var o=$('mout');o.textContent='';if(!r.deployments.length){mshow('No deployments yet on '+r.account);return}
 r.deployments.forEach(function(x){o.appendChild(mrow(x.name+': '+x.format+' / '+x.model+' '+x.version+', '+x.sku+', '+x.state))})}).catch(function(e){mshow(e.message)})};
$('stop').onclick=function(){if(run)post('/ai/studio/browser/stop',{id:run})};
}());
</script></body></html>"""
