(function () {
'use strict';

/* ================= helpers ================= */
const $ = (id) => document.getElementById(id);
function h(tag, props, ...kids) {
  const n = document.createElement(tag);
  if (props) for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k === 'class') n.className = v;
    else if (k === 'text') n.textContent = v;
    else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    n.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
  return n;
}
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* private mode */ } },
};
const PATHS = {
  today: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  learn: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v4"/>',
  plan: '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
  progress: '<path d="M4 20V10M10 20V4M16 20v-8M2 20h20"/>',
  settings: '<path d="M4 6h8M16 6h4M4 12h2M10 12h10M4 18h12M20 18h0"/><circle cx="14" cy="6" r="2"/><circle cx="8" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
  lesson: '<path d="M21 12a8 8 0 0 1-11.6 7.1L3 21l1.9-6.2A8 8 0 1 1 21 12z"/>',
  study: '<path d="M4 4h12a4 4 0 0 1 4 4v12H8a4 4 0 0 1-4-4V4z"/><path d="M4 16a4 4 0 0 1 4-4h12"/>',
  alarm: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0"/>',
  send: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
};
function ic(name) {
  const t = document.createElement('template');
  t.innerHTML = '<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">' + PATHS[name] + '</svg>';
  return t.content.firstChild;
}

/* ================= constants ================= */
const LANGS = [
  { id: 'en', name: 'English', native: 'English', rec: 'en-IN', tts: 'en-IN' },
  { id: 'hi', name: 'Hindi', native: 'हिन्दी', rec: 'hi-IN', tts: 'hi-IN' },
  { id: 'gu', name: 'Gujarati', native: 'ગુજરાતી', rec: 'gu-IN', tts: 'gu-IN' },
  { id: 'fr', name: 'French', native: 'Français', rec: 'fr-FR', tts: 'fr-FR' },
  { id: 'hinglish', name: 'Hinglish', native: 'Hinglish', rec: 'en-IN', tts: 'en-IN' },
];
const LEVELS = [{ id: 'beginner', name: 'Beginner' }, { id: 'intermediate', name: 'Intermediate' }, { id: 'pro', name: 'Pro' }];
const MODES = [
  { id: 'language', name: 'Language partner', blurb: 'Chat and get corrections on screen.', icon: 'lesson' },
  { id: 'interview', name: 'Interview coach', blurb: 'Mock questions, tips and a score.', icon: 'learn' },
];
const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const SUN_FIRST = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const TABS = [['today', 'Today'], ['learn', 'Learn'], ['plan', 'Plan'], ['progress', 'Progress'], ['settings', 'Settings']];
const KIND = { lesson: 'Scheduled calls' };
const langOf = (id) => LANGS.find((l) => l.id === id) || LANGS[0];
const levelName = (id) => (LEVELS.find((l) => l.id === id) || LEVELS[0]).name;
const modeName = (id) => (MODES.find((m) => m.id === id) || MODES[0]).name;

/* ================= state ================= */
let token = store.get('bolo.token', '');
const pref = Object.assign({ rate: 0.95, autoSpeak: true, stt: 'auto', tts: 'auto' }, store.get('bolo.pref', {}));
const learnCfg = Object.assign({ language: 'en', mode: 'language', level: 'beginner', topic: '', notes: 'en', minutes: 10 }, store.get('bolo.learn', {}));
const S = { st: null, agenda: [], prog: null, tab: 'today', planKind: 'lesson', sig: {}, deepLinked: false };
function savePref() { store.set('bolo.pref', pref); }
function saveLearn() { store.set('bolo.learn', learnCfg); }

/* ================= api ================= */
class ApiError extends Error { constructor(msg, status) { super(msg); this.status = status; } }
async function api(path, opts = {}) {
  const headers = {};
  if (token) headers['X-Token'] = token;
  let body;
  if (opts.raw !== undefined) { body = opts.raw; headers['Content-Type'] = opts.type || 'application/octet-stream'; }
  else if (opts.body !== undefined) { body = JSON.stringify(opts.body); headers['Content-Type'] = 'application/json'; }
  const r = await fetch(path, { method: opts.method || 'GET', headers, body });
  if (r.status === 401) { showLogin(); throw new ApiError('auth', 401); }
  if (!r.ok) {
    const j = await r.json().catch(() => ({}));
    let d = j.detail;
    if (Array.isArray(d)) d = d.map((x) => x.msg).join(', ');
    throw new ApiError(d || 'Something went wrong (' + r.status + ')', r.status);
  }
  if (opts.blob) return r.blob();
  if (r.status === 204) return null;
  return r.json();
}

let toastTimer = null;
function toast(msg) {
  const t = $('toast'); t.textContent = msg; t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => { t.hidden = true; }, 4200);
}

/* ================= date helpers (server time zone, read from strings) ================= */
const pad = (n) => String(n).padStart(2, '0');
const fmtDate = (d) => d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
const parseDate = (s) => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };
const addDays = (s, n) => { const d = parseDate(s); d.setDate(d.getDate() + n); return fmtDate(d); };
function fmtNext(iso) {
  if (!iso) return 'Off';
  const d = iso.slice(0, 10), t = iso.slice(11, 16), today = S.st.now.slice(0, 10);
  if (d === today) return 'Today ' + t;
  if (d === addDays(today, 1)) return 'Tomorrow ' + t;
  return SUN_FIRST[parseDate(d).getDay()] + ' ' + t;
}
function fmtDays(days) {
  if (days.length === 7) return 'Every day';
  if (days.join() === '0,1,2,3,4') return 'Weekdays';
  if (days.join() === '5,6') return 'Weekends';
  return days.map((d) => DAYS[d]).join(', ');
}
function addMinutes(hhmm, mins) {
  const t = (Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5)) + mins) % 1440;
  return pad(Math.floor(t / 60)) + ':' + pad(t % 60);
}

/* ================= shell ================= */
function showLogin() { $('app').hidden = true; $('login').hidden = false; }
function showApp() { $('login').hidden = true; $('app').hidden = false; }

function buildTabs() {
  const box = $('tabs'); box.textContent = '';
  for (const [id, label] of TABS) {
    const b = h('button', { class: 'tab', type: 'button', 'data-tab': id, onclick: () => go(id) }, ic(id), label);
    box.append(b);
  }
}
function go(tab, fromHash) {
  S.tab = tab; S.sig[tab] = null;
  for (const [id] of TABS) $('v-' + id).hidden = id !== tab;
  for (const b of $('tabs').children) b.getAttribute('data-tab') === tab ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current');
  if (!fromHash && location.hash !== '#' + tab) history.replaceState(null, '', '#' + tab);
  window.scrollTo(0, 0);
  if (tab === 'progress') loadProgress();
  if (S.st) renderActive();
}
function once(view, sig, fn) {
  const s = JSON.stringify(sig);
  if (S.sig[view] === s) return;
  S.sig[view] = s; fn();
}

/* ================= data loading ================= */
async function refresh() {
  try {
    const [st, ag, pr] = await Promise.all([api('/api/state'), api('/api/agenda'), api('/api/progress')]);
    S.st = st; S.agenda = ag.items; S.prog = pr;
    showApp();
    $('clock').textContent = st.tz.split('/').pop().replace('_', ' ') + ' ' + st.now.slice(11, 16);
    renderRings();
    renderActive();
    deepLink();
  } catch (e) { if (e.status !== 401) console.warn('refresh failed', e.message); }
}
async function loadProgress() {
  try { S.prog = await api('/api/progress'); S.sig.progress = null; if (S.tab === 'progress') renderProgress(); } catch (e) { /* keep old */ }
}
function renderActive() {
  if (!S.st) return;
  ({ today: renderToday, learn: renderLearn, plan: renderPlan, progress: renderProgress, settings: renderSettings })[S.tab]();
}
function deepLink() {
  if (S.deepLinked) return;
  S.deepLinked = true;
  const id = Number(new URLSearchParams(location.search).get('plan'));
  if (!id) { const t = location.hash.slice(1); if (TABS.some((x) => x[0] === t)) go(t, true); return; }
  const p = S.st.plans.find((x) => x.id === id);
  history.replaceState(null, '', location.pathname);
  if (p && p.kind === 'lesson') { prefillFromPlan(p); go('learn'); toast('Your lesson is ready. Tap Start.'); }
  else go('today');
}
function prefillFromPlan(p) {
  Object.assign(learnCfg, { language: p.language, mode: p.mode, level: p.level, topic: p.topic, minutes: p.duration_min });
  saveLearn();
}

/* ================= today ================= */
function pill(status) {
  const map = { done: ['Done', 'good'], now: ['Now', 'now'], upcoming: ['Later', ''], missed: ['Missed', 'bad'], passed: ['Rang', ''] };
  const [t, c] = map[status] || [status, ''];
  return h('span', { class: 'pill ' + c }, t);
}
function renderToday() {
  const st = S.st;
  once('today', { n: st.now.slice(0, 16), a: S.agenda, c: st.capabilities, ch: st.channel, l: st.telegram_linked, p: st.paused, s: S.prog && S.prog.streak }, () => {
    const hour = Number(st.now.slice(11, 13));
    const greet = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
    const date = parseDate(st.now.slice(0, 10)).toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'long' });
    const nxt = S.agenda.find((i) => i.status === 'now' || i.status === 'upcoming');
    const streak = S.prog ? S.prog.streak : 0;
    const hero = h('div', { class: 'card hero' },
      h('p', { class: 'eyebrow', style: 'color:inherit;opacity:.75', text: date }),
      h('h1', { text: greet }),
      h('p', { class: 'muted', text: streak > 0 ? streak + (streak === 1 ? ' day streak. Keep it going.' : ' day streak. Keep it going.') : 'Practise once today to start a streak.' }),
      h('div', { class: 'next' },
        nxt ? [h('span', { class: 'small', style: 'opacity:.8', text: nxt.status === 'now' ? 'Happening now' : 'Next up' }), h('b', { text: nxt.title + ' at ' + nxt.time })]
            : [h('span', { class: 'small', style: 'opacity:.8', text: 'Nothing else planned' }), h('b', { text: 'Add a plan or start a lesson' })]));

    const banners = [];
    if (!st.capabilities.ai.length) banners.push(banner('The server has no AI key yet, so lessons cannot start. Add GROQ_API_KEY to the .env file.'));
    if (st.channel === 'console') banners.push(banner('Telegram is not set up, so reminders only print in the server console.', 'Set up', 'settings'));
    else if (!st.telegram_linked) banners.push(banner('Open ' + (st.bot_username ? '@' + st.bot_username : 'your bot') + ' in Telegram and send /start to receive reminders.', 'Details', 'settings'));
    if (st.paused) banners.push(banner('Reminders are paused.', 'Resume', 'settings'));

    const list = h('div', null);
    if (!S.agenda.length) list.append(h('p', { class: 'empty', text: 'Nothing planned for today.' }));
    for (const it of S.agenda) {
      list.append(h('button', { class: 'item' + (it.status === 'passed' ? ' dim' : ''), type: 'button', onclick: () => openAgenda(it) },
        h('span', { class: 'kicon k-' + it.kind }, ic(it.kind)),
        h('span', { class: 'grow' }, h('div', { class: 't', text: it.title }),
          h('div', { class: 'small muted', text: it.time + (it.end_time ? ' to ' + it.end_time : '') + (it.kind === 'lesson' ? ' · ' + levelName(it.level) : '') })),
        pill(it.status)));
    }
    $('v-today').replaceChildren(hero, ...banners,
      h('div', { class: 'card' }, h('h2', { text: "Today's plan" }), list),
      h('div', { class: 'row' },
        h('button', { class: 'btn indigo grow', type: 'button', onclick: () => go('learn') }, ic('learn'), 'Start a lesson'),
        h('button', { class: 'btn quiet', type: 'button', onclick: () => { S.planKind = 'lesson'; go('plan'); } }, ic('plan'), 'Plan')));
  });
}
function banner(text, label, tab) {
  return h('div', { class: 'banner' }, h('span', { class: 'grow', text }), label && h('button', { class: 'link', type: 'button', onclick: () => go(tab), text: label }));
}
function openAgenda(it) {
  const p = S.st.plans.find((x) => x.id === it.plan_id);
  if (!p) return;
  if (p.kind === 'lesson') { prefillFromPlan(p); go('learn'); }
  else { S.planKind = p.kind; go('plan'); }
}

/* ================= plan ================= */
function planMeta(p) {
  if (p.kind === 'lesson') return [langOf(p.language).name, levelName(p.level), modeName(p.mode), fmtDays(p.days) + ' at ' + p.time, p.duration_min + ' min'].join(' · ') + (p.topic ? ' · ' + p.topic : '');
  if (p.kind === 'study') return fmtDays(p.days) + ' at ' + p.time + ' to ' + addMinutes(p.time, p.duration_min) + ' · ' + p.duration_min + ' min' + (p.pomodoro ? ' · 25/5 focus' : '');
  return fmtDays(p.days) + ' at ' + p.time + ' · snooze ' + p.snooze_min + ' min · up to ' + p.max_rings + ' rings';
}
function renderPlan() {
  const st = S.st;
  once('plan', { k: S.planKind, p: st.plans, n: st.now.slice(0, 16) }, () => {
    const seg = h('div', { class: 'seg', role: 'group', 'aria-label': 'Plan type' },
      Object.entries(KIND).map(([k, label]) => h('button', { type: 'button', 'aria-pressed': String(S.planKind === k), onclick: () => { S.planKind = k; S.sig.plan = null; renderPlan(); } }, label)));
    const blurb = { lesson: 'At the scheduled time, Bolo calls you for a conversation of up to 10 minutes.' }[S.planKind];
    const plans = st.plans.filter((p) => p.kind === S.planKind);
    const list = h('div', { class: 'view' });
    if (!plans.length) list.append(h('div', { class: 'card' }, h('p', { class: 'empty', text: 'Nothing here yet. Add your first scheduled call.' })));
    for (const p of plans) list.append(planCard(p));
    $('v-plan').replaceChildren(
      seg,
      h('div', { class: 'row between' }, h('p', { class: 'muted small grow', text: blurb }),
        h('button', { class: 'btn sm', type: 'button', onclick: () => openSheet(S.planKind) }, ic('plus'), 'Add')),
      list);
  });
}
function planCard(p) {
  const del = h('button', { class: 'btn sm danger', type: 'button', text: 'Delete' });
  del.addEventListener('click', async () => {
    if (del.dataset.sure !== '1') { del.dataset.sure = '1'; del.textContent = 'Tap again'; setTimeout(() => { del.dataset.sure = ''; del.textContent = 'Delete'; }, 3000); return; }
    try { await api('/api/plans/' + p.id, { method: 'DELETE' }); await refresh(); } catch (e) { toast(e.message); }
  });
  const test = h('button', { class: 'btn sm quiet', type: 'button', text: 'Test now' });
  test.addEventListener('click', async () => {
    test.disabled = true;
    try { const r = await api('/api/plans/' + p.id + '/test', { method: 'POST' }); toast(r.ok ? 'Test sent.' : r.detail); await refresh(); } catch (e) { toast(e.message); }
    test.disabled = false;
  });
  return h('div', { class: 'plan' + (p.active ? '' : ' off') },
    h('div', { class: 'row' }, h('span', { class: 'kicon k-' + p.kind }, ic(p.kind)),
      h('div', { class: 'grow' }, h('div', { style: 'font-weight:600', text: p.display_title }), h('div', { class: 'meta', text: planMeta(p) }))),
    h('div', { class: 'next', text: p.active ? 'Next: ' + fmtNext(p.next_run) : 'Turned off' }),
    h('div', { class: 'acts' },
      h('button', { class: 'btn sm quiet', type: 'button', text: p.active ? 'Turn off' : 'Turn on', onclick: async () => { try { await api('/api/plans/' + p.id, { method: 'PATCH', body: { active: !p.active } }); await refresh(); } catch (e) { toast(e.message); } } }),
      test, h('button', { class: 'btn sm quiet', type: 'button', text: 'Edit', onclick: () => openSheet(p.kind, p) }), del));
}

/* ---- plan form (bottom sheet) ---- */
function chipRow(options, value, onPick) {
  const wrap = h('div', { class: 'chips', role: 'group' });
  const draw = (cur) => wrap.replaceChildren(...options.map((o) => h('button', { class: 'chip', type: 'button', 'aria-pressed': String(o.id === cur), onclick: () => { onPick(o.id); draw(o.id); } }, o.label)));
  draw(value);
  return wrap;
}
function field(label, control, id) { return h('div', { class: 'field' }, h('label', { for: id, text: label }), control); }
function closeSheet() { $('sheetLayer').hidden = true; document.body.classList.remove('locked'); }
function openSheet(kind, plan) {
  const lim = S.st.limits;
  const f = Object.assign({ kind, title: '', language: learnCfg.language, mode: 'language', level: 'beginner', topic: '', days: [0, 1, 2, 3, 4], time: kind === 'alarm' ? '06:30' : '19:00',
    duration_min: kind === 'lesson' ? Math.min(10, lim.lesson_max) : kind === 'study' ? 60 : 1, pomodoro: kind === 'study', snooze_min: 5, max_rings: 3 }, plan || {});
  const sheet = $('sheet');
  const err = h('p', { class: 'msgerr', role: 'alert' });
  const parts = [h('h2', { text: plan ? 'Edit scheduled call' : 'New scheduled call' })];

  const sel = (id, opts, val, set) => {
    const s = h('select', { id }, opts.map((o) => h('option', { value: String(o.v), selected: String(o.v) === String(val) }, o.t)));
    s.addEventListener('change', () => set(s.value)); return s;
  };
  if (kind === 'lesson') {
    parts.push(h('div', { class: 'field' }, h('span', { class: 'lbl', text: 'Language' }), chipRow(LANGS.map((l) => ({ id: l.id, label: l.native })), f.language, (v) => { f.language = v; })));
    parts.push(h('div', { class: 'field' }, h('span', { class: 'lbl', text: 'Level' }), chipRow(LEVELS.map((l) => ({ id: l.id, label: l.name })), f.level, (v) => { f.level = v; })));
    parts.push(h('div', { class: 'grid2' },
      field('Mode', sel('fMode', MODES.map((m) => ({ v: m.id, t: m.name })), f.mode, (v) => { f.mode = v; }), 'fMode'),
      field('Call length', sel('fLen', lengthOptions(lim.lesson_max, [5, 8, 10]).map((v) => ({ v, t: v + ' minutes' })), f.duration_min, (v) => { f.duration_min = Number(v); }), 'fLen')));
    const topic = h('input', { id: 'fTopic', type: 'text', maxlength: '120', value: f.topic, placeholder: 'e.g. ordering food, Class 10 Science, accounts job' });
    topic.addEventListener('input', () => { f.topic = topic.value; });
    parts.push(field('Topic (optional)', topic, 'fTopic'));
  } else if (kind === 'study') {
    const title = h('input', { id: 'fTitle', type: 'text', maxlength: '60', value: f.title, placeholder: 'e.g. Maths revision' });
    title.addEventListener('input', () => { f.title = title.value; });
    parts.push(field('Subject', title, 'fTitle'));
    parts.push(field('Length', sel('fLen', lengthOptions(lim.study_max, [25, 30, 45, 60, 90, 120, 180, 240]).map((v) => ({ v, t: v + ' minutes' })), f.duration_min, (v) => { f.duration_min = Number(v); }), 'fLen'));
    const pomo = h('input', { id: 'fPomo', type: 'checkbox', checked: f.pomodoro });
    pomo.addEventListener('change', () => { f.pomodoro = pomo.checked; });
    parts.push(h('label', { class: 'switch', for: 'fPomo' }, h('span', null, h('b', { text: 'Focus and break rhythm' }), h('div', { class: 'small muted', text: '25 minutes of work, then a 5 minute break, with a nudge for each.' })), pomo));
  } else {
    const title = h('input', { id: 'fTitle', type: 'text', maxlength: '60', value: f.title, placeholder: 'e.g. Wake up' });
    title.addEventListener('input', () => { f.title = title.value; });
    parts.push(field('Label', title, 'fTitle'));
    parts.push(h('div', { class: 'grid2' },
      field('Snooze', sel('fSnooze', [5, 10, 15, 20].map((v) => ({ v, t: v + ' minutes' })), f.snooze_min, (v) => { f.snooze_min = Number(v); }), 'fSnooze'),
      field('Rings', sel('fRings', [1, 3, 5, 8].map((v) => ({ v, t: v + (v === 1 ? ' ring' : ' rings') })), f.max_rings, (v) => { f.max_rings = Number(v); }), 'fRings')));
  }
  // days and time
  const boxes = DAYS.map((d, i) => { const cb = h('input', { type: 'checkbox', value: String(i), 'aria-label': d, checked: f.days.includes(i) }); return cb; });
  const setDays = (fn) => boxes.forEach((cb) => { cb.checked = fn(Number(cb.value)); });
  parts.push(h('div', { class: 'field' }, h('span', { class: 'lbl', text: 'Days' }),
    h('div', { class: 'days', role: 'group', 'aria-label': 'Days' }, boxes.map((cb, i) => h('label', { class: 'day' }, cb, h('span', { text: DAYS[i].slice(0, 2) })))),
    h('div', { class: 'chips' },
      [['Every day', () => setDays(() => true)], ['Weekdays', () => setDays((i) => i < 5)], ['Weekends', () => setDays((i) => i > 4)]].map(([t, fn]) => h('button', { class: 'btn sm quiet', type: 'button', text: t, onclick: fn })))));
  const time = h('input', { id: 'fTime', type: 'time', value: f.time, required: true });
  parts.push(field('Time', time, 'fTime'));

  const save = h('button', { class: 'btn block', type: 'button', text: 'Save' });
  save.addEventListener('click', async () => {
    const days = boxes.filter((cb) => cb.checked).map((cb) => Number(cb.value));
    if (!days.length) { err.textContent = 'Choose at least one day.'; return; }
    if (!time.value) { err.textContent = 'Choose a time.'; return; }
    const body = { kind, title: f.title, language: f.language, mode: f.mode, level: f.level, topic: f.topic, days, time: time.value,
      duration_min: f.duration_min, pomodoro: !!f.pomodoro, snooze_min: f.snooze_min, max_rings: f.max_rings };
    save.disabled = true; err.textContent = '';
    try {
      await api(plan ? '/api/plans/' + plan.id : '/api/plans', { method: plan ? 'PUT' : 'POST', body });
      closeSheet(); toast('Saved.'); await refresh();
    } catch (e) { err.textContent = e.message; }
    save.disabled = false;
  });
  parts.push(err, h('div', { class: 'grid2' }, h('button', { class: 'btn quiet block', type: 'button', text: 'Cancel', onclick: closeSheet }), save));
  sheet.replaceChildren(...parts);
  $('sheetLayer').hidden = false; document.body.classList.add('locked');
}
function lengthOptions(max, base) {
  const out = base.filter((v) => v <= max);
  if (!out.includes(max) && max <= base[base.length - 1]) out.push(max);
  return [...new Set(out)].sort((a, b) => a - b);
}
$('sheetLayer').addEventListener('click', (e) => { if (e.target === $('sheetLayer')) closeSheet(); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('sheetLayer').hidden) closeSheet(); });

/* ================= learn (setup) ================= */
function renderLearn() {
  const st = S.st;
  once('learn', { c: st.capabilities, lm: st.limits.lesson_max }, () => {
    const lim = st.limits.lesson_max;
    if (learnCfg.minutes > lim) learnCfg.minutes = lim;
    const noAI = !st.capabilities.ai.length;
    const start = h('button', { class: 'btn block indigo', type: 'button', disabled: noAI, onclick: () => startSession() }, ic('learn'), 'Start lesson');
    $('v-learn').replaceChildren(
      h('div', { class: 'card', style: 'display:grid;gap:14px' },
        h('div', { class: 'field' }, h('span', { class: 'lbl', text: 'I want to practise' }),
          chipRow(LANGS.map((l) => ({ id: l.id, label: l.native })), learnCfg.language, (v) => { learnCfg.language = v; saveLearn(); })),
        h('div', { class: 'field' }, h('span', { class: 'lbl', text: 'Level' }),
          chipRow(LEVELS.map((l) => ({ id: l.id, label: l.name })), learnCfg.level, (v) => { learnCfg.level = v; saveLearn(); })),
        h('div', { class: 'field' }, h('span', { class: 'lbl', text: 'Mode' }), modePicker())),
      h('div', { class: 'card', style: 'display:grid;gap:14px' },
        (() => { const i = h('input', { id: 'lTopic', type: 'text', maxlength: '120', value: learnCfg.topic, placeholder: 'e.g. ordering food, Class 10 Science, accounts job' }); i.addEventListener('input', () => { learnCfg.topic = i.value; saveLearn(); }); return field('Topic (optional)', i, 'lTopic'); })(),
        h('div', { class: 'grid2' },
          field('Notes on screen in', (() => { const s = h('select', { id: 'lNotes' }, LANGS.map((l) => h('option', { value: l.id, selected: l.id === learnCfg.notes }, l.name))); s.addEventListener('change', () => { learnCfg.notes = s.value; saveLearn(); }); return s; })(), 'lNotes'),
          field('Length', (() => { const s = h('select', { id: 'lLen' }, lengthOptions(lim, [3, 5, 8, 10, 15, 20, 30]).map((v) => h('option', { value: String(v), selected: v === learnCfg.minutes }, v + ' minutes'))); s.addEventListener('change', () => { learnCfg.minutes = Number(s.value); saveLearn(); }); return s; })(), 'lLen'))),
      noAI ? banner('Add GROQ_API_KEY to the server .env file to enable lessons.') : null,
      start,
      h('p', { class: 'muted small', text: 'Lessons are capped at ' + lim + ' minutes. Say or type your answers; the tutor replies out loud.' }));
  });
}
function modePicker() {
  const box = h('div', { class: 'modes', role: 'group' });
  const draw = () => box.replaceChildren(...MODES.map((m) => h('button', { class: 'mode', type: 'button', 'aria-pressed': String(learnCfg.mode === m.id), onclick: () => { learnCfg.mode = m.id; saveLearn(); draw(); } },
    h('span', { class: 'kicon k-lesson' }, ic(m.icon)), h('span', null, h('b', { text: m.name }), h('span', { class: 'small muted', text: m.blurb })))));
  draw();
  return box;
}

/* ================= progress ================= */
function renderProgress() {
  const p = S.prog;
  if (!p) { $('v-progress').replaceChildren(h('p', { class: 'empty', text: 'Loading...' })); return; }
  once('progress', p, () => {
    const max = Math.max(10, ...p.week.map((w) => w.minutes));
    const bars = h('div', { class: 'bars' }, p.week.map((w, i) => h('div', { class: 'bar' },
      h('em', { text: w.minutes ? String(Math.round(w.minutes)) : '' }),
      h('i', { class: i === p.week.length - 1 ? 'today' : '', style: 'height:' + Math.max(3, (w.minutes / max) * 100) + 'px' }),
      h('span', { text: w.label.slice(0, 2) }))));
    const maxLang = Math.max(1, ...p.by_language.map((l) => l.minutes));
    const langs = p.by_language.length
      ? p.by_language.map((l) => h('div', { style: 'display:grid;gap:4px;margin-top:10px' },
          h('div', { class: 'row between small' }, h('b', { text: langOf(l.language).name }), h('span', { class: 'muted', text: l.minutes + ' min · ' + l.sessions + (l.sessions === 1 ? ' session' : ' sessions') })),
          h('div', { class: 'hbar' }, h('i', { style: 'width:' + (l.minutes / maxLang) * 100 + '%' }))))
      : [h('p', { class: 'empty', text: 'Finish a lesson to see your languages here.' })];
    const rows = p.recent.length
      ? h('table', null, p.recent.map((s) => h('tr', null,
          h('td', { class: 't', text: s.day.slice(5) }),
          h('td', { text: s.kind === 'study' ? 'Study block' : langOf(s.language).name + ' · ' + levelName(s.level) + ' · ' + modeName(s.mode) }),
          h('td', { class: 't', style: 'text-align:right', text: s.minutes + ' min' }))))
      : h('p', { class: 'empty', text: 'No sessions yet.' });
    $('v-progress').replaceChildren(
      h('div', { class: 'tiles' },
        tile(p.streak, p.streak === 1 ? 'day streak' : 'day streak'), tile(Math.round(p.week_minutes), 'min this week'), tile(Math.round(p.study_minutes_total), 'min studied')),
      h('div', { class: 'card' }, h('h2', { text: 'Last 7 days' }), bars),
      h('div', { class: 'card' }, h('h2', { text: 'Languages' }), ...langs),
      h('div', { class: 'card' }, h('h2', { text: 'Recent sessions' }), rows));
  });
}
const tile = (n, label) => h('div', { class: 'tile' }, h('b', { text: String(n) }), h('span', { text: label }));

/* ================= settings ================= */
function renderSettings() {
  const st = S.st;
  once('settings', { c: st.capabilities, ch: st.channel, l: st.telegram_linked, p: st.paused, a: st.auth_enabled, b: st.bot_username, n: st.notifications }, () => {
    const cap = st.capabilities;
    const sel = (id, opts, val, set) => { const s = h('select', { id }, opts.map(([v, t]) => h('option', { value: v, selected: v === val }, t))); s.addEventListener('change', () => { set(s.value); savePref(); }); return s; };
    const rate = h('input', { id: 'sRate', type: 'range', min: '0.7', max: '1.2', step: '0.05', value: String(pref.rate) });
    rate.addEventListener('input', () => { pref.rate = Number(rate.value); savePref(); });
    const auto = h('input', { id: 'sAuto', type: 'checkbox', checked: pref.autoSpeak });
    auto.addEventListener('change', () => { pref.autoSpeak = auto.checked; savePref(); });
    const pause = h('input', { id: 'sPause', type: 'checkbox', checked: st.paused });
    pause.addEventListener('change', async () => { try { await api('/api/paused', { method: 'POST', body: { paused: pause.checked } }); await refresh(); } catch (e) { toast(e.message); } });

    const tg = st.channel === 'console'
      ? [h('span', { class: 'pill bad' }, h('span', { class: 'dot off' }), 'Telegram not set up'), h('p', { class: 'small muted', text: 'Reminders only print in the server console. Add TELEGRAM_BOT_TOKEN to .env and restart.' })]
      : st.telegram_linked
        ? [h('span', { class: 'pill good' }, h('span', { class: 'dot on' }), 'Telegram linked'),
           h('button', { class: 'btn sm quiet', type: 'button', text: 'Unlink', onclick: async () => { try { await api('/api/telegram/unlink', { method: 'POST' }); await refresh(); } catch (e) { toast(e.message); } } })]
        : [h('span', { class: 'pill bad' }, h('span', { class: 'dot off' }), 'Not linked yet'),
           h('p', { class: 'small muted', text: 'Open ' + (st.bot_username ? '@' + st.bot_username : 'your bot') + ' in Telegram and send /start.' })];

    const notes = st.notifications.length
      ? h('table', null, st.notifications.map((n) => h('tr', null,
          h('td', { class: 't', text: new Date(n.sent_at).toLocaleString(undefined, { weekday: 'short', hour: '2-digit', minute: '2-digit' }) }),
          h('td', null, h('span', { class: n.ok ? 'pill good' : 'pill bad', text: n.ok ? 'Sent' : 'Failed' }), ' ' + (n.title || 'Deleted plan') + ' · ' + n.detail))))
      : h('p', { class: 'empty', text: 'Nothing sent yet.' });

    const install = h('div', { id: 'installBox' });
    if (deferredInstall) install.append(h('button', { class: 'btn quiet', type: 'button', text: 'Install Bolo on this phone', onclick: doInstall }));
    else install.append(h('p', { class: 'small muted', text: 'To install: open the browser menu and choose Add to Home screen. This needs an https address.' }));

    $('v-settings').replaceChildren(
      h('div', { class: 'card', style: 'display:grid;gap:12px' }, h('h2', { text: 'Reminders' }),
        h('div', { class: 'row' }, tg),
        h('label', { class: 'switch', for: 'sPause' }, h('span', { text: 'Pause all reminders and alarms' }), pause)),
      h('div', { class: 'card', style: 'display:grid;gap:12px' }, h('h2', { text: 'Voice' }),
        field('Speech recognition', sel('sStt', [['auto', 'Automatic'], ['browser', 'Browser (Chrome on Android)'], ['whisper', 'Whisper on server (works on iPhone)']], pref.stt, (v) => { pref.stt = v; }), 'sStt'),
        field('Voice replies', sel('sTts', [['auto', 'Automatic (neural voice when the server has one)'], ['browser', "Phone's own voice only"]], pref.tts, (v) => { pref.tts = v; }), 'sTts'),
        field('Speaking speed', rate, 'sRate'),
        h('label', { class: 'switch', for: 'sAuto' }, h('span', { text: 'Read replies aloud automatically' }), auto)),
      h('div', { class: 'card', style: 'display:grid;gap:8px' }, h('h2', { text: 'Server' }),
        status('AI tutor', cap.ai.length ? cap.ai.join(' then ') : 'No key set', cap.ai.length > 0),
        status('Whisper speech recognition', cap.stt ? 'Available' : 'Needs GROQ_API_KEY', cap.stt),
        status('Neural voice', cap.tts ? 'On' : 'Off (phone voices are used)', true),
        status('Password', st.auth_enabled ? 'On' : 'Off. Set DASHBOARD_TOKEN before sharing the address.', st.auth_enabled),
        st.auth_enabled ? h('button', { class: 'btn quiet', type: 'button', text: 'Log out', onclick: () => { token = ''; store.set('bolo.token', ''); showLogin(); } }) : null),
      h('div', { class: 'card' }, h('h2', { text: 'Install' }), install),
      h('div', { class: 'card' }, h('h2', { text: 'Recent reminders' }), notes));
  });
}
function status(label, value, ok) {
  return h('div', { class: 'row between small' }, h('span', { text: label }), h('span', { class: 'pill ' + (ok ? 'good' : 'bad'), text: value }));
}
let deferredInstall = null;
window.addEventListener('beforeinstallprompt', (e) => { e.preventDefault(); deferredInstall = e; S.sig.settings = null; if (S.st && S.tab === 'settings') renderSettings(); });
async function doInstall() { if (!deferredInstall) return; deferredInstall.prompt(); await deferredInstall.userChoice; deferredInstall = null; S.sig.settings = null; renderSettings(); }

/* ================= alarm overlay ================= */
let audioCtx = null, ringTimer = null, ringId = null;
function unlockAudio() {
  try { audioCtx = audioCtx || new (window.AudioContext || window.webkitAudioContext)(); if (audioCtx.state === 'suspended') audioCtx.resume(); } catch (e) { /* no audio */ }
}
document.addEventListener('pointerdown', unlockAudio, { passive: true });
function beep() {
  if (!audioCtx || audioCtx.state !== 'running') return;
  const t = audioCtx.currentTime, o = audioCtx.createOscillator(), g = audioCtx.createGain();
  o.type = 'sine'; o.frequency.value = 880;
  g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.25, t + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.35);
  o.connect(g); g.connect(audioCtx.destination); o.start(t); o.stop(t + 0.4);
}
function ringOnce() { beep(); setTimeout(beep, 450); if (navigator.vibrate) navigator.vibrate([300, 150, 300]); }
function renderRings() {
  const rings = S.st.rings;
  const layer = $('ring');
  if (!rings.length) {
    if (!layer.hidden) { layer.hidden = true; clearInterval(ringTimer); ringTimer = null; ringId = null; document.title = 'Bolo'; document.body.classList.remove('locked'); }
    return;
  }
  const r = rings[0];
  $('ringTitle').textContent = r.title;
  $('ringCount').textContent = 'Alarm · ring ' + r.count + ' of ' + r.max_rings;
  $('ringSnooze').textContent = 'Snooze ' + r.snooze_min + ' min';
  $('bell').replaceChildren(ic('alarm'));
  ringId = r.id;
  document.title = 'Alarm: ' + r.title;
  if (layer.hidden) { layer.hidden = false; document.body.classList.add('locked'); ringOnce(); ringTimer = setInterval(ringOnce, 1600); }
}
async function ringAction(kind) {
  if (!ringId) return;
  try { await api('/api/rings/' + ringId + '/' + kind, { method: 'POST' }); } catch (e) { toast(e.message); }
  await refresh();
}
$('ringDismiss').addEventListener('click', () => ringAction('dismiss'));
$('ringSnooze').addEventListener('click', () => ringAction('snooze'));

/* ================= tutor session ================= */
const T = { on: false, cfg: null, history: [], endAt: 0, total: 0, startedAt: 0, turns: 0, busy: false, finished: false, wrapAsked: false, interviewReport: false,
  state: 'idle', timer: null, speakId: 0, audio: null, rec: null, mr: null, voices: [], warned: {}, endArm: null };
const CIRC = 2 * Math.PI * 19;
const SILENT = 'data:audio/wav;base64,UklGRigAAABXQVZFZm10IBAAAAABAAEARKwAAIhYAQACABAAAABkYXRhAgAAAAEA';
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const synth = window.speechSynthesis;
if (synth) { const lv = () => { T.voices = synth.getVoices() || []; }; lv(); if (synth.addEventListener) synth.addEventListener('voiceschanged', lv); }

function sttMethod() {
  const canWhisper = S.st.capabilities.stt && navigator.mediaDevices && window.MediaRecorder;
  if (pref.stt === 'whisper') return canWhisper ? 'whisper' : (SR ? 'browser' : 'none');
  if (pref.stt === 'browser') return SR ? 'browser' : (canWhisper ? 'whisper' : 'none');
  return canWhisper ? 'whisper' : SR ? 'browser' : 'none';
}
function setState(s) {
  T.state = s;
  const mic = $('mic');
  mic.dataset.s = s;
  mic.replaceChildren(ic(s === 'listening' || s === 'speaking' ? 'stop' : 'learn'));
  mic.setAttribute('aria-label', s === 'listening' ? 'Stop listening' : s === 'speaking' ? 'Stop speaking' : 'Speak');
  $('status').textContent = {
    idle: sttMethod() === 'none' ? 'Voice input is not available here. Type your answer.' : 'Tap the mic and speak',
    listening: 'Listening. Tap the mic when you are done.',
    thinking: 'Thinking...',
    speaking: 'Speaking. Tap the mic to stop.',
  }[s];
}
function addBubble(role, text, note) {
  const m = h('div', { class: 'msg ' + role }, h('div', { class: 'bubble', text }));
  if (note) m.append(h('div', { class: 'note' }, h('i', { text: 'Note' }), note));
  if (role === 'bot') m.append(h('button', { class: 'replay', type: 'button', text: 'Replay', onclick: () => speak(text, true) }));
  $('logIn').append(m); scrollLog();
  return m;
}
function scrollLog() { const l = $('log'); l.scrollTop = l.scrollHeight; }

function startSession() {
  unlockAudio();
  T.audio = T.audio || new Audio();
  T.audio.src = SILENT; T.audio.play().catch(() => {});   // unlocks audio on iPhone, inside the tap
  if (synth) { try { synth.speak(new SpeechSynthesisUtterance('')); } catch (e) { /* ignore */ } }
  const cfg = Object.assign({}, learnCfg);
  Object.assign(T, { on: true, cfg, history: [], turns: 0, busy: false, finished: false, wrapAsked: false, interviewReport: false, startedAt: Date.now(), total: cfg.minutes * 60000, endAt: Date.now() + cfg.minutes * 60000 });
  $('logIn').replaceChildren();
  $('sTitle').textContent = langOf(cfg.language).native + ' · ' + levelName(cfg.level) + ' · ' + modeName(cfg.mode);
  $('textIn').value = ''; $('textIn').disabled = false; $('sendBtn').disabled = false; $('sendBtn').replaceChildren(ic('send'));
  $('endBtn').textContent = 'End';
  $('session').hidden = false; document.body.classList.add('locked');
  setState('idle');
  clearInterval(T.timer); T.timer = setInterval(timerTick, 500); timerTick();
  getReply(false);
}
function timerTick() {
  const left = Math.max(0, T.endAt - Date.now());
  const s = Math.ceil(left / 1000);
  $('tText').textContent = Math.floor(s / 60) + ':' + pad(s % 60);
  $('tRing').setAttribute('stroke-dashoffset', String(CIRC * (1 - left / T.total)));
  if (left <= 60000 && !T.wrapAsked) T.wrapAsked = true;
  if (left <= 0 && !T.finished) finishSession(true);
}
async function getReply(wrap) {
  T.busy = true; setState('thinking');
  try {
    const history = T.history.slice(-20);
    const r = await api('/api/tutor/chat', { method: 'POST', body: { language: T.cfg.language, mode: T.cfg.mode, level: T.cfg.level, topic: T.cfg.topic, notes: T.cfg.notes, history, wrap_up: !!wrap } });
    if (T.finished || !T.on) return;
    T.history.push({ role: 'assistant', content: r.say });
    addBubble('bot', r.say, r.note);
    if (wrap && T.cfg.mode === 'interview') T.interviewReport = true;
    setState('idle');
    speak(r.say, false);
  } catch (e) {
    if (e.status === 401) return;
    const d = h('div', { class: 'sys' }, e.message, h('button', { type: 'button', text: 'Retry', onclick: () => { d.remove(); getReply(wrap); } }));
    $('logIn').append(d); scrollLog(); setState('idle');
  } finally { T.busy = false; }
}
function send(text) {
  text = (text || '').trim();
  if (!text || T.busy || T.finished) return;
  stopSpeaking(); stopListening();
  $('textIn').value = '';
  T.history.push({ role: 'user', content: text.slice(0, 1500) });
  T.turns += 1;
  addBubble('user', text);
  const wrap = T.wrapAsked; if (wrap) T.wrapAsked = false;
  getReply(wrap);
}
$('composer').addEventListener('submit', (e) => { e.preventDefault(); send($('textIn').value); });

/* ---- speaking ---- */
function pickVoice(code) {
  const want = code.toLowerCase(), base = want.split('-')[0];
  const norm = (v) => v.lang.replace('_', '-').toLowerCase();
  return T.voices.find((v) => norm(v) === want) || T.voices.find((v) => norm(v).split('-')[0] === base) || null;
}
function stopSpeaking() {
  T.speakId += 1;
  if (synth) synth.cancel();
  if (T.audio) { T.audio.onended = null; T.audio.pause(); }
  if (T.state === 'speaking') setState('idle');
}
async function speak(text, force) {
  if (!text || (!pref.autoSpeak && !force) || !T.on) return;
  stopSpeaking();
  const id = T.speakId;
  if (S.st.capabilities.tts && pref.tts !== 'browser') {
    try {
      const blob = await api('/api/speech/tts', { method: 'POST', body: { text, language: T.cfg.language }, blob: true });
      if (id !== T.speakId) return;
      T.audio.src = URL.createObjectURL(blob);
      T.audio.onended = () => { if (T.speakId === id && T.state === 'speaking') setState('idle'); };
      await T.audio.play();
      setState('speaking');
      return;
    } catch (e) { if (id !== T.speakId) return; /* fall back to the phone's voice */ }
  }
  speakBrowser(text, id);
}
function speakBrowser(text, id) {
  if (!synth) return;
  const lang = langOf(T.cfg.language);
  const u = new SpeechSynthesisUtterance(text);
  const v = pickVoice(lang.tts);
  if (v) { u.voice = v; u.lang = v.lang; }
  else {
    u.lang = lang.tts;
    if (lang.id === 'gu' && !T.warned.gu) { T.warned.gu = true; toast('No Gujarati voice found on this phone. Install one in your text-to-speech settings.'); }
  }
  u.rate = Number(pref.rate) || 0.95;
  u.onstart = () => { if (T.speakId === id) setState('speaking'); };
  u.onend = u.onerror = () => { if (T.speakId === id && T.state === 'speaking') setState('idle'); };
  synth.speak(u);
}

/* ---- listening ---- */
function stopListening() {
  if (T.rec) { try { T.rec.stop(); } catch (e) { /* ignore */ } }
  if (T.mr && T.mr.state === 'recording') { try { T.mr.stop(); } catch (e) { /* ignore */ } }
}
function listenBrowser() {
  let failed = false;
  const rec = new SR();
  T.rec = rec;
  rec.lang = langOf(T.cfg.language).rec; rec.interimResults = true; rec.continuous = false; rec.maxAlternatives = 1;
  $('textIn').value = ''; $('textIn').disabled = true;
  rec.onresult = (e) => { let out = ''; for (let i = 0; i < e.results.length; i++) out += e.results[i][0].transcript + ' '; $('textIn').value = out.trim(); };
  rec.onerror = (e) => {
    failed = true;
    if (e.error === 'not-allowed' || e.error === 'service-not-allowed') toast('The microphone is blocked. Allow it in your browser settings.');
    else if (e.error === 'no-speech') toast('Did not hear anything. Tap the mic and try again.');
    else if (e.error === 'language-not-supported') toast('This browser cannot listen in ' + langOf(T.cfg.language).name + '. Turn on Whisper in Settings, or type.');
    else if (e.error !== 'aborted') toast('Voice input error: ' + e.error);
  };
  rec.onend = () => {
    T.rec = null; $('textIn').disabled = false;
    if (T.state === 'listening') setState('idle');
    const t = $('textIn').value.trim();
    if (t && !failed) send(t);
  };
  try { rec.start(); setState('listening'); } catch (e) { toast('Could not start the microphone.'); setState('idle'); }
}
async function listenWhisper() {
  let stream;
  try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }
  catch (e) { toast('The microphone is blocked. Allow it in your browser settings.'); return; }
  const mime = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg'].find((m) => MediaRecorder.isTypeSupported(m)) || '';
  const mr = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
  const chunks = [];
  T.mr = mr;
  mr.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
  const cap = setTimeout(() => { if (mr.state === 'recording') mr.stop(); }, 30000);
  mr.onstop = async () => {
    clearTimeout(cap); stream.getTracks().forEach((t) => t.stop()); T.mr = null;
    if (T.finished) return;
    const blob = new Blob(chunks, { type: mr.mimeType || mime || 'audio/webm' });
    if (blob.size < 800) { toast('Did not hear anything. Tap the mic and try again.'); setState('idle'); return; }
    setState('thinking'); $('status').textContent = 'Transcribing...';
    try {
      const r = await api('/api/speech/transcribe?language=' + T.cfg.language, { method: 'POST', raw: blob, type: blob.type });
      if (r.text) send(r.text); else { toast('Did not catch that. Try again.'); setState('idle'); }
    } catch (e) { if (e.status !== 401) toast(e.message); setState('idle'); }
  };
  mr.start(); setState('listening');
}
$('mic').addEventListener('click', () => {
  if (!T.on || T.finished) return;
  unlockAudio();
  if (T.state === 'speaking') { stopSpeaking(); setState('idle'); return; }
  if (T.state === 'listening') { stopListening(); return; }
  if (T.state !== 'idle' || T.busy) return;
  const m = sttMethod();
  if (m === 'whisper') listenWhisper(); else if (m === 'browser') listenBrowser(); else toast('Voice input is not available here. Type your answer.');
});

/* ---- ending ---- */
async function finishSession(timeUp) {
  if (T.finished) return;
  if (T.cfg.mode === 'interview' && T.turns >= 1 && !T.interviewReport && !T.busy) {
    T.busy = true; setState('thinking'); $('status').textContent = 'Preparing your interview report...';
    try {
      const r = await api('/api/tutor/chat', { method: 'POST', body: { language: T.cfg.language, mode: T.cfg.mode, level: T.cfg.level, topic: T.cfg.topic, notes: T.cfg.notes, history: T.history.slice(-20), wrap_up: true } });
      T.history.push({ role: 'assistant', content: r.say });
      addBubble('bot', r.say, r.note); T.interviewReport = true;
    } catch (e) { if (e.status !== 401) toast('Could not prepare the interview report.'); }
    finally { T.busy = false; }
  }
  T.finished = true;
  clearInterval(T.timer); stopSpeaking(); stopListening();
  const minutes = Math.min(T.cfg.minutes, Math.round(((Date.now() - T.startedAt) / 60000) * 10) / 10);
  let saved = false;
  if (T.turns >= 1) {
    try { await api('/api/sessions', { method: 'POST', body: { kind: 'lesson', language: T.cfg.language, mode: T.cfg.mode, level: T.cfg.level, minutes, turns: T.turns } }); saved = true; }
    catch (e) { /* shown below */ }
  }
  $('textIn').disabled = true; $('sendBtn').disabled = true; $('status').textContent = '';
  const box = h('div', { class: 'card done' },
    h('h2', { text: timeUp ? 'Time is up' : 'Session ended' }),
    T.turns >= 1
      ? h('p', { class: 'muted', text: minutes + ' minutes and ' + T.turns + (T.turns === 1 ? ' answer' : ' answers') + (saved ? '. Saved to your progress.' : '. Could not save to progress.') })
      : h('p', { class: 'muted', text: 'No answers were given, so nothing was saved.' }),
    h('button', { class: 'btn block indigo', type: 'button', text: 'Done', onclick: closeSession }));
  $('logIn').append(box); scrollLog();
}
function closeSession() {
  T.on = false; clearInterval(T.timer);
  $('session').hidden = true; document.body.classList.remove('locked');
  S.sig = {}; refresh(); go('today');
}
$('endBtn').addEventListener('click', () => {
  if (T.finished) return closeSession();
  if (T.turns === 0) { T.finished = true; stopSpeaking(); stopListening(); return closeSession(); }
  const b = $('endBtn');
  if (b.dataset.arm !== '1') { b.dataset.arm = '1'; b.textContent = 'Tap again'; setTimeout(() => { b.dataset.arm = ''; b.textContent = 'End'; }, 3000); return; }
  b.dataset.arm = ''; finishSession(false);
});

/* ================= login, start, pwa ================= */
function doLogin() {
  token = $('pw').value; $('pwErr').textContent = '';
  api('/api/state').then(() => { store.set('bolo.token', token); refresh(); }).catch((e) => { if (e.status === 401) $('pwErr').textContent = 'Wrong password.'; });
}
$('pwGo').addEventListener('click', doLogin);
$('pw').addEventListener('keydown', (e) => { if (e.key === 'Enter') doLogin(); });
window.addEventListener('hashchange', () => { const t = location.hash.slice(1); if (TABS.some((x) => x[0] === t) && t !== S.tab) go(t, true); });
document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });

buildTabs();
go('today', true);
refresh();
setInterval(() => { if (!document.hidden && !T.on) refresh(); }, 10000);

if ('serviceWorker' in navigator && (location.protocol === 'https:' || location.hostname === 'localhost')) {
  navigator.serviceWorker.register('/sw.js').catch(() => { /* optional */ });
}
})();
