// Runs on the Azure Pricing Calculator. Acts only when this tab was opened by Cloud Command Center.
(async () => {
  const ask = (m) => new Promise((r) => chrome.runtime.sendMessage(m, (x) => { void chrome.runtime.lastError; r(x); }));
  const task = await ask({ type: 'task?' });
  if (!task) return;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const box = (msg, ok) => { let d = document.getElementById('ccc-box');
    if (!d) { d = document.createElement('div'); d.id = 'ccc-box';
      d.style.cssText = 'position:fixed;z-index:2147483647;top:16px;right:16px;max-width:420px;padding:14px 16px;color:#fff;font:14px system-ui;border-radius:10px;box-shadow:0 4px 20px #0008';
      document.body.appendChild(d); }
    d.style.background = ok === false ? '#7f1d1d' : '#0f172a';
    d.textContent = 'Cloud Command Center: ' + msg; ask({ type: 'status', text: msg, ok }); };
  const fail = (msg) => { box('stopped – ' + msg, false); ask({ type: 'done', text: msg }); };
  const update = (patch) => ask({ type: 'update', patch });
  const norm = (s) => String(s || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const button = (name) => [...document.querySelectorAll('button')].find((b) =>
    (norm(b.getAttribute('aria-label')) === name || norm(b.textContent) === name) && b.offsetParent !== null);
  // The monthly total. The sticky header shows "$14,301 / Estimated monthly cost" (no cents once it is large) and the footer shows
  // "Estimated monthly cost  US$14,301.47". The footer is exact, so it wins; the sum of the per-service "Monthly:" rows is the
  // fallback. Never returns a zero total while any service has a price (that was the "$0.00" bug).
  const readTotal = () => {
    const t = (document.body.innerText || '').replace(/\u00a0/g, ' ');
    const num = (s) => parseFloat(String(s).replace(/[^\d.]/g, '')) || 0;
    const foot = /Estimated monthly cost\s*([^\s\d]{0,4}\s?[\d,]+\.\d{2})/i.exec(t);
    const head = /([^\s\d]{0,4}\s?[\d,]+(?:\.\d{1,2})?)\s*\/?\s*Estimated monthly cost/i.exec(t);
    let sum = 0; const re = /Monthly:\s*[^\s\d]{0,4}\s?([\d,]+\.\d{2})/g; let r;
    while ((r = re.exec(t))) sum += num(r[1]);
    const cand = [foot && foot[1].trim(), head && head[1].trim()].filter((x) => x && num(x) > 0);
    if (cand.length) return cand[0];
    return sum > 0 ? 'US$' + sum.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '';
  };
  const addBtn = (slug) => document.querySelector('button.pickerItem__button--add[data-slug="' + CSS.escape(slug) + '"]');

  // Read-only task: the BOQ alignment check page asked to read the services inside a shared estimate link.
  // The estimate that the link opened is read from the page itself (the calculator's saved local estimates are not used: they can be other estimates).
  if (task.read) {
    const sleepR = (ms) => new Promise((r) => setTimeout(r, ms));
    const grab = () => (document.body.innerText || '').replace(/\u00a0/g, ' ');
    let txt = '', err = '';
    for (let i = 0; i < 240; i++) {                     // up to about 2 minutes
      await sleepR(500);
      txt = grab();
      if (/Too many estimates open/i.test(txt)) { err = 'the calculator has the maximum of 10 estimates open. Close some estimates in the calculator (the x on each tab), then read the link again.'; break; }
      if (/Estimated monthly cost/i.test(txt) && /Add services to estimate/i.test(txt) && (/Monthly:\s*\S/.test(txt) || i > 120)) { await sleepR(2000); txt = grab(); break; }
    }
    const lines = txt.split('\n').map((x) => x.trim()).filter(Boolean);
    const name = lines[0] && lines[0].length < 120 ? lines[0] : '';
    const s = txt.indexOf('Add services to estimate'), e = txt.indexOf('CURRENCY');
    const body = (s >= 0 ? txt.slice(s, e > s ? e : s + 12000) : txt).slice(0, 18000);
    const tot = (/Estimated monthly cost\s*\n?\s*([^\s\d]{0,4}\s?[\d,]+\.\d{2})/i.exec(body) || /([^\s\d]{0,4}\s?[\d,]+\.\d{2})\s*\/?\s*Estimated monthly cost/i.exec(txt) || [])[1] || '';
    const ok = !err && /Monthly:\s*\S/.test(body);
    ask({ type: 'estimate', estimate: { estimateName: name }, text: 'ESTIMATE NAME: ' + name + '\n' + body, total: tot,
      error: ok ? '' : (err || 'the calculator did not show any services for this link (it may be an empty estimate).') });
    return;
  }

  // Wait for the calculator to finish loading.
  for (let i = 0; i < 360 && !document.querySelector('button.pickerItem__button--add'); i++) await sleep(250);
  if (!document.querySelector('button.pickerItem__button--add')) return fail('the calculator page did not load. Close this tab and try again.');

  const hasDb = async () => (indexedDB.databases ? (await indexedDB.databases()).some((d) => d.name === 'localforage') : true);
  const openDb = () => new Promise((res, rej) => { const r = indexedDB.open('localforage'); r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error); });
  let db = null;
  const kv = async (k, v) => {
    if (!db) db = await openDb();
    return new Promise((r, j) => { const s = db.transaction('keyvaluepairs', v === undefined ? 'readonly' : 'readwrite').objectStore('keyvaluepairs');
      const q = v === undefined ? s.get(k) : s.put(v, k); q.onsuccess = () => r(v === undefined ? q.result : true); q.onerror = () => j(q.error); }); };
  const plan = task.plan;

  try {
    if (task.phase === 'new') {
      box('preparing a new, empty estimate…');
      let est = (await hasDb()) ? await kv('azure_calculator_v3_estimates') : null;
      if (!est || !Object.keys(est).length) {           // brand-new browser profile: let the calculator create its storage first
        const b = addBtn('virtual-machines'); if (!b) return fail('the calculator layout changed (no Virtual Machines button).');
        b.click();
        for (let i = 0; i < 80 && !(est && Object.keys(est).length); i++) { await sleep(250); if (await hasDb()) { db = null; est = await kv('azure_calculator_v3_estimates').catch(() => null); } }
        if (!est || !Object.keys(est).length) return fail('could not find the calculator estimate storage.');
      }
      const act = await kv('azure_calculator_v3_active_estimate_id');
      const base = est[act] || Object.values(est)[0];
      const id = crypto.randomUUID();
      est[id] = Object.assign(JSON.parse(JSON.stringify(base)), { id, saved: false, estimateName: String(plan.name || 'Estimate').slice(0, 120), modules: [] });
      await kv('azure_calculator_v3_estimates', est); await kv('azure_calculator_v3_active_estimate_id', id);
      await update({ phase: 'fill', estimate: id });
      box('new estimate created, reloading…');
      await sleep(800); location.reload(); return;
    }

    if (task.phase === 'fill') {
      const act = await kv('azure_calculator_v3_active_estimate_id');
      if (act !== task.estimate) return fail('a different estimate is open. Click "Copy calculator data" again to start over.');
      const count = async () => (((await kv('azure_calculator_v3_estimates'))[act] || {}).modules || []).length;
      if ((await count()) !== 0) return fail('the new estimate is not empty. Click "Copy calculator data" again to start over.');
      for (let i = 0; i < plan.lines.length; i++) {
        box(`adding service ${i + 1} of ${plan.lines.length}… keep this tab open.`);
        const b = addBtn(plan.lines[i][0]);
        if (!b) return fail('the calculator has no "' + plan.lines[i][0] + '" service (page changed).');
        b.click();
        let k = 0; while ((await count()) < i + 1 && k < 160) { await sleep(250); k++; }
        if (k >= 160) return fail('adding "' + plan.lines[i][0] + '" timed out.');
      }
      const est = await kv('azure_calculator_v3_estimates');
      const mods = est[act].modules;
      if (mods.map((m) => m.serviceSlug).join(',') !== plan.lines.map((l) => l[0]).join(',')) return fail('the services in the calculator do not match the data.');
      const applySet = (st, set) => { if (set.cccZero) { for (const k of Object.keys(st)) { if (typeof st[k] === 'number' && /(count|units|instances|hours|nodes|users|servers|vcores|capacity|quantity|gb|operations|executions|messages|requests|transactions|ingested|devices|seats|minutes|calls|circuits|resources|policyunits)$/i.test(k) && !/factor$/i.test(k)) st[k] = 0; } } for (const [k, v] of Object.entries(set)) { if (k !== 'cccZero') st[k] = v; } };
  mods.forEach((m, i) => applySet(m.currentModuleState, plan.lines[i][1]));
      est[act].estimateName = String(plan.name || est[act].estimateName).slice(0, 120);
      let anyCal = false;                                   // "set quantity" placeholders: price one probe quantity first
      plan.lines.forEach((l, i) => { const c = l[2]; if (!c || c.fit) return; anyCal = true;
        Object.assign(mods[i].currentModuleState, c.pre || {}); mods[i].currentModuleState[c.field] = c.probe; if (c.count) mods[i].currentModuleState[c.count] = 1; });
      await kv('azure_calculator_v3_estimates', est);
      await update({ phase: anyCal ? 'cal' : 'share' });
      box(`${mods.length} services configured, reloading so the calculator recalculates prices…`);
      await sleep(800); location.reload(); return;
    }

    if (task.phase === 'cal') {
      // Pass 2: the calculator has priced the probe quantity; scale each placeholder so it equals the billed amount.
      box('calibrating the placeholder services to their billed amounts…');
      const wantIdx = plan.lines.map((l, i) => (l[2] && !l[2].fit ? i : -1)).filter((i) => i >= 0);
      let est = null, mods = [];
      for (let k = 0; k < 160; k++) {                       // wait until the probe quantities are priced
        est = await kv('azure_calculator_v3_estimates'); const act = await kv('azure_calculator_v3_active_estimate_id');
        mods = ((est || {})[act] || {}).modules || [];
        if (mods.length === plan.lines.length && wantIdx.every((i) => Number((mods[i].currentModuleState || {}).total) > 0)) break;
        await sleep(500);
      }
      const act2 = await kv('azure_calculator_v3_active_estimate_id');
      const pts = {};
      for (const i of wantIdx) {
        const c = plan.lines[i][2], st = mods[i] && mods[i].currentModuleState; if (!st) continue;
        const p = Number(st.total) || 0;
        if (!(p > 0)) continue;                             // could not price the probe: left as a $0 placeholder, reported at the end
        const free = Number(c.free) || 0;                   // free allowance in the same unit (Azure Monitor: 5 GB a month)
        const q = free + c.target / (p / (c.probe - free)); // quantity that costs the billed amount (linear above the free allowance)
        if (c.count) { const n = Math.max(1, Math.ceil(q / c.cap)); st[c.count] = n; st[c.field] = Math.round((q / n) * 100) / 100; }
        else { st[c.field] = Math.round(q * 10000) / 10000; pts[i] = [c.probe, p, st[c.field]]; }
      }
      est[act2].modules = mods;
      await kv('azure_calculator_v3_estimates', est);
      await update({ phase: 'share', calpts: pts });
      box('placeholder quantities set from the bill, reloading so the calculator recalculates prices…');
      await sleep(800); location.reload(); return;
    }

    if (task.phase === 'share') {
      box('prices calculated. Saving the estimate and creating the share link…');
      const enabled = async (name, ms) => { let x = null; for (let i = 0; i < ms / 250; i++) { x = button(name); if (x && !x.disabled) return x; await sleep(250); } return null; };
      let save = null;
      for (let i = 0; i < 120 && !(save = button('save estimate')); i++) await sleep(250);
      if (!save) return fail('no "Save estimate" button found. Click Share yourself and paste the link into Cloud Command Center.');
      if (save.disabled) {
        if (!task.login) {
          await update({ login: true });
          const login = button('log in') || button('sign in');
          box('please sign in to the Azure Calculator (one time). Filling continues automatically after sign-in.');
          if (login) login.click();
        } else box('waiting for you to finish signing in to the Azure Calculator…');
        save = await enabled('save estimate', 600000);
        if (!save) return fail('sign-in did not finish within 10 minutes.');
      }
      await sleep(4000);                                   // let every module finish pricing
      let total = readTotal();
      for (let i = 0; i < 40 && (!total || !/[1-9]/.test(total)); i++) { await sleep(250); total = readTotal(); }   // header still recalculating
      const calReport = [];
      try {
        const wantIdx = plan.lines.map((l, i) => (l[2] ? i : -1)).filter((i) => i >= 0);
        if (wantIdx.length) {
          let mods = [];
          for (let k = 0; k < 60; k++) {
            const e2 = await kv('azure_calculator_v3_estimates'), a2 = await kv('azure_calculator_v3_active_estimate_id');
            mods = ((e2 || {})[a2] || {}).modules || [];
            if (mods.length === plan.lines.length && wantIdx.every((i) => Number((mods[i].currentModuleState || {}).total) > 0)) break;
            await sleep(500);
          }
          const fitIdx = wantIdx.filter((i) => plan.lines[i][2].fit);
          if (!task.fitted && fitIdx.length) {               // lines priced from the bill: scale their quantity to the billed amount
            const e3 = await kv('azure_calculator_v3_estimates'), a3 = await kv('azure_calculator_v3_active_estimate_id');
            const m3 = ((e3 || {})[a3] || {}).modules || []; const pts = Object.assign({}, task.calpts || {}); let changed = false;
            for (const i of fitIdx) {
              const c = plan.lines[i][2], st = (m3[i] || {}).currentModuleState; if (!st) continue;
              const p0 = Number(st.total) || 0, q0 = Number(st[c.field]) || 0, t = c.target;
              if (!(p0 > 0) || !(q0 > 0) || Math.abs(p0 - t) <= Math.max(0.05, 0.005 * t)) continue;
              let q1 = q0 * t / p0; if (c.cap) q1 = Math.min(q1, c.cap);
              q1 = Math.round(q1 * 10000) / 10000; if (q1 === q0) continue;
              st[c.field] = q1; pts[i] = [q0, p0, q1]; changed = true;
            }
            await update({ fitted: true, calpts: pts });
            if (changed) { await kv('azure_calculator_v3_estimates', e3); box('matching every service to its billed amount…'); await sleep(800); location.reload(); return; }
          }
          if (!task.refined && task.calpts) {                 // one secant refinement for services that are not linear (free allowances, tiers)
            const e3 = await kv('azure_calculator_v3_estimates'), a3 = await kv('azure_calculator_v3_active_estimate_id');
            const m3 = ((e3 || {})[a3] || {}).modules || []; let changed = false;
            for (const i of wantIdx) {
              const pt = task.calpts[i], c = plan.lines[i][2], st = (m3[i] || {}).currentModuleState; if (!pt || !st) continue;
              const p1 = Number(st.total) || 0, t = c.target;
              if (Math.abs(p1 - t) <= Math.max(0.05, 0.01 * t) || pt[0] === pt[2] || p1 === pt[1]) continue;
              const slope = (p1 - pt[1]) / (pt[2] - pt[0]), q2 = pt[2] + (t - p1) / slope;
              if (q2 > 0 && isFinite(q2)) { st[c.field] = Math.round(Math.min(q2, c.cap || Infinity) * 10000) / 10000; changed = true; }
            }
            if (changed) { await kv('azure_calculator_v3_estimates', e3); await update({ refined: true }); box('fine-tuning the quantities to the billed amounts…'); await sleep(800); location.reload(); return; }
          }
          for (const i of wantIdx) {
            const st = (mods[i] || {}).currentModuleState || {};
            calReport.push({ label: String((/billed|calibrated/i.test(st.displayName || '') ? st.displayName : (plan.lines[i][0] + ': ' + (st.description || ''))) || plan.lines[i][0]).slice(0, 120), target: plan.lines[i][2].target, got: Math.round((Number(st.total) || 0) * 100) / 100 });
          }
          total = readTotal() || total;
        }
      } catch (e) { /* the report is informational */ }
      save.click();
      box('estimate saved, creating the share link…');
      const RX = /https:\/\/azure\.com\/e\/[A-Za-z0-9]{8,64}/;
      const findLink = () => {
        for (const x of document.querySelectorAll('input, textarea')) { const m = RX.exec(String(x.value || '')); if (m) return m[0]; }
        for (const d of document.querySelectorAll('[role="dialog"], [aria-modal="true"]')) { const m = RX.exec(d.innerText || ''); if (m) return m[0]; }
        return '';
      };
      let url = '';
      for (let attempt = 0; attempt < 3 && !url; attempt++) {
        const share = await enabled('share estimate', 90000) || await enabled('share', 5000);   // Share is disabled until the save finishes
        if (!share) break;
        share.click();
        for (let i = 0; i < 120 && !(url = findLink()); i++) await sleep(250);
      }
      if (!url) return fail('the share link did not appear. Click Share yourself and paste the link into Cloud Command Center.');
      const close = [...document.querySelectorAll('[role="dialog"] button, [aria-modal="true"] button')].find((x) => /close|cancel/i.test((x.getAttribute('aria-label') || '') + x.textContent));
      if (close) close.click();
      box('done – share link sent back to Cloud Command Center: ' + url + (total ? ' (total ' + total + ')' : ''));
      ask({ type: 'done', url, total, cal: calReport });
    }
  } catch (e) { fail(String(e && e.message || e)); }
})();
