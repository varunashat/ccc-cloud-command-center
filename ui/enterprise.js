(function(){
if(window.__cccEnt)return;window.__cccEnt=1;
var IC={home:'<path d="M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z"/>',inv:'<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/>',calc:'<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M8 7h8M8 12h2M12 12h2M16 12h0M8 16h2M12 16h2"/>',cat:'<path d="M4 7l8-4 8 4-8 4zM4 12l8 4 8-4M4 17l8 4 8-4"/>',
m365:'<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 7l9 6 9-6"/>',waf:'<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M9 12l2 2 4-4"/>',boq:'<path d="M9 11l3 3 8-8"/><path d="M20 12v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h9"/>',hub:'<circle cx="12" cy="12" r="3"/><circle cx="4" cy="6" r="2"/><circle cx="20" cy="6" r="2"/><circle cx="4" cy="18" r="2"/><circle cx="20" cy="18" r="2"/><path d="M6 7l4 3M18 7l-4 3M6 17l4-3M18 17l-4-3"/>',
dep:'<path d="M12 3v12M7 10l5 5 5-5M5 21h14"/>',pa:'<path d="M3 20h18M6 16V9M11 16V5M16 16v-5M21 16V8"/>',ig:'<rect x="4" y="4" width="16" height="16" rx="5"/><circle cx="12" cy="12" r="3.6"/><path d="M16.8 7.2h.01"/>',cg:'<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',ai:'<path d="M12 3l2 5 5 2-5 2-2 5-2-5-5-2 5-2z"/>',dms:'<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 13h7M9 17h7"/>',prop:'<path d="M4 4h16v16H4z"/><path d="M8 9h8M8 13h8M8 17h5"/>',jobs:'<path d="M3 12h4l3-8 4 16 3-8h4"/>',set:'<circle cx="12" cy="12" r="3"/><path d="M19 12a7 7 0 0 0-.1-1.2l2-1.5-2-3.4-2.3.9a7 7 0 0 0-2-1.2L14 3h-4l-.6 2.6a7 7 0 0 0-2 1.2l-2.3-.9-2 3.4 2 1.5A7 7 0 0 0 5 12c0 .4 0 .8.1 1.2l-2 1.5 2 3.4 2.3-.9c.6.5 1.3.9 2 1.2L10 21h4l.6-2.6c.7-.3 1.4-.7 2-1.2l2.3.9 2-3.4-2-1.5c.1-.4.1-.8.1-1.2z"/>',tam:'<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>'};
var ic=function(k){return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'+(IC[k]||IC.home)+'</svg>'};
var NAV=[['Overview',[['Home','/#work-home','home']]],
['Assess & price',[['Client Inventory','/#work-assessment','inv'],['Pricing Calculator & BOQ','/#work-pricing','calc'],['Azure services & SKUs','/azure-catalog','cat']]],
['Assessments',[['Well-Architected assessment','/waf-assessment','waf'],['Microsoft 365 assessment','/m365-assessment','m365'],['BOQ alignment check','/boq-compliance','boq'],['Assessment Hub','/#hub','hub'],['Environment & Deployment','/#hub-deployment','dep']]],
['Cost & partner',[['Partner Center Azure (EA / CSP)','/partner-azure','pa'],['Cost Growth (Seven Seas)','/cost-growth','cg'],['Incremental growth (all customers)','/incremental-growth','cg']]],
['AI & documents',[['AI Foundry','/#work-foundry','ai'],['AI Foundry Studio','/foundry-studio','ai'],['Ask CCC (RAG agent)','/rag-agent','ai'],['DMS Search','/#work-dms','dms'],['Noventiq Proposal Studio','/#work-proposal','prop']]],
['Social Networking',[['Instagram','/social/instagram','ig']]],
['Operations',[['Jobs & CIO Review','/#work-jobs','jobs'],['Connections & Settings','/#work-settings','set'],['Weather forecast','/weather','home']]],
['Business',[['TAM Dashboard','/tam','tam']]]];
var $=function(s,r){return(r||document).querySelector(s)},$$=function(s,r){return[].slice.call((r||document).querySelectorAll(s))};
var LOGO='<svg viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2.2" stroke-linecap="round"><path d="M4 15a5 5 0 0 1 4-7.9A6 6 0 0 1 19.5 9 4 4 0 0 1 19 17H7"/><path d="M9 13l2 2 4-4"/></svg>';
var path=location.pathname.replace(/\/$/,'')||'/';
function titleFor(){var m={'/waf-assessment':['Assessments','Well-Architected assessment'],'/m365-assessment':['Assessments','Microsoft 365 assessment'],'/boq-compliance':['Assessments','BOQ alignment check'],'/partner-azure':['Cost & partner','Partner Center Azure'],'/cost-growth':['Cost & partner','Cost Growth'],'/incremental-growth':['Cost & partner','Incremental growth (all customers)'],'/azure-catalog':['Assess & price','Azure services & SKUs'],'/tam':['Business','TAM Dashboard'],'/foundry-studio':['AI & documents','AI Foundry Studio'],'/social/instagram':['Social Networking','Instagram'],'/rag-agent':['AI & documents','Ask CCC (RAG agent)'],'/weather':['Operations','Weather forecast']};return m[path]||['','']}
/* ---- dashboard: regroup the existing sidebar so every area is grouped and has an icon ---- */
function regroup(){var nav=$('nav.workspace-nav');if(!nav)return false;var as=$$('a',nav);if(as.length<6)return false;
 var by={};as.forEach(function(a){by[a.textContent.trim()]=a});
 var hrefs={};as.forEach(function(a){hrefs[(a.getAttribute('href')||'').replace(/^\//,'')]=1});
 var tpl=as.filter(function(a){return (a.getAttribute('href')||'').charAt(0)==='/'})[0]||as[0];
 NAV.forEach(function(g){g[1].forEach(function(it){var h=it[1].replace(/^\//,'');if(by[it[0]]||hrefs[h])return;   /* page missing from this sidebar: add it */
  var a=document.createElement('a');a.className=tpl.className.replace(/\b(active|on|current)\b/g,'').trim();a.href=it[1];a.textContent=it[0];a.dataset.cccAdded='1';nav.appendChild(a);by[it[0]]=a;as.push(a)})});
 var map={'Well-Architected assessment':'Azure Well-Architected assessment','Azure services & SKUs':'Azure services and SKUs'};
 var sig=as.map(function(a){return a.textContent.trim()}).join('|');if(nav.dataset.sig===sig&&nav.dataset.ent)return true;
 $$('.ccc-grp',nav).forEach(function(x){x.remove()});var frag=document.createDocumentFragment(),used={};
 NAV.forEach(function(g){var items=[];g[1].forEach(function(it){var a=by[it[0]]||by[map[it[0]]];if(a){used[a.textContent.trim()]=1;items.push([a,it])}});
  if(!items.length)return;var h=document.createElement('div');h.className='ccc-grp ent';h.textContent=g[0];frag.appendChild(h);
  items.forEach(function(p){var a=p[0];$$('svg',a).forEach(function(s){s.remove()});a.insertAdjacentHTML('afterbegin',ic(p[1][2]));var t=a.textContent.trim();if(map[p[1][0]]&&t===map[p[1][0]])a.lastChild.textContent=p[1][0];frag.appendChild(a)})});
 as.forEach(function(a){if(!used[a.textContent.trim()])frag.appendChild(a)});
 nav.appendChild(frag);nav.dataset.ent=1;nav.dataset.sig=as.map(function(a){return a.textContent.trim()}).join('|');return true}
function dashboard(){var n=0;var t=setInterval(function(){regroup();if(++n>30)clearInterval(t)},400);new MutationObserver(function(){regroup()}).observe(document.body,{childList:true,subtree:true})}
/* ---- module pages: sidebar + top bar identical to the dashboard ---- */
function shell(){var wrap=$('.wrap');if(!wrap||$('.ccc-side'))return;document.body.classList.add('ccc-mod');
 var side=document.createElement('aside');side.className='ccc-side';
 var h='<a class="ccc-brand" href="/#work-home"><span class="ccc-logo2">'+LOGO+'</span><span><b>Cloud Command Center</b><small>Noventiq · Seven Seas</small></span></a><nav>';
 NAV.forEach(function(g){h+='<div class="ccc-g">'+g[0]+'</div>';g[1].forEach(function(it){var on=it[1].charAt(1)!=='#'&&it[1]===path;h+='<a class="ccc-l'+(on?' on':'')+'" href="'+it[1]+'">'+ic(it[2])+'<span>'+it[0]+'</span></a>'})});
 side.innerHTML=h+'</nav>';
 var bar=document.createElement('header');bar.className='ccc-bar';var t=titleFor();
 bar.innerHTML='<button class="ccc-burger2" aria-label="Menu">&#9776;</button><div class="crumb">Cloud Command Center'+(t[0]?' / '+t[0]:'')+(t[1]?' / <b>'+t[1]+'</b>':'')+'</div><div class="sp"></div><span class="chip" id="ccc-ck"></span>'+(window.CCC_USER?'<span class="chip">'+String(window.CCC_USER).replace(/</g,'&lt;')+'</span>':'')+'<a class="so" href="/ui/signout">Sign out</a>';
 document.body.insertBefore(bar,document.body.firstChild);document.body.insertBefore(side,document.body.firstChild);
 $('.ccc-burger2',bar).onclick=function(e){e.stopPropagation();document.body.classList.toggle('ccc-menu')};
 document.addEventListener('click',function(e){if(document.body.classList.contains('ccc-menu')&&!e.target.closest('.ccc-side'))document.body.classList.remove('ccc-menu')});
 function ck(){var c=$('#ccc-ck');if(c)try{c.textContent=new Date().toLocaleString('en-GB',{timeZone:'Asia/Dubai',weekday:'short',day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'})+' GST'}catch(e){}}ck();setInterval(ck,30000)}
function init(){if($('aside.hosted-sidebar')||$('#ccc-theme-js')||location.pathname==='/'){dashboard();return}shell()}
if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init);else init();
}());
