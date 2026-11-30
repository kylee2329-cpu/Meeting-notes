/* ===========================================================
   store.js — 이 기기 저장소 (localStorage)
   · 열쇠/동기화 설정 · 회의록 · 화면 설정 · 오프라인 큐
   · 서버가 없어도 이 저장소만으로 바로 적고 볼 수 있다
   =========================================================== */

const K = {
  items: 'mn.items.v1',
  sync: 'mn.sync.v1',
  ui: 'mn.ui.v1',
  theme: 'mn.theme.v1',
  queue: 'mn.queue.v1',
};

/* 데모(?demo=1)는 실제 보관함과 섞이지 않게 따로 저장한다 */
let NS = '';
export function setNamespace(ns) { NS = ns ? String(ns) : ''; }
const k = (base) => (NS ? base.replace('mn.', `mn.${NS}.`) : base);

function read(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function write(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}

const clip = (v, n) => String(v == null ? '' : v).slice(0, n);

export function todayStr(d = new Date()) {
  const p = (n) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/* ── 회의록 ── */
export function loadItems() {
  const v = read(k(K.items), null);
  return Array.isArray(v?.items) ? v.items.map(normalizeItem) : [];
}

export function saveItems(items) {
  return write(k(K.items), { v: 1, updatedAt: Date.now(), items: items.map(normalizeItem) });
}

export function normalizeTodo(t) {
  if (typeof t === 'string') return { text: clip(t, 300).trim(), done: false, due: '' };
  return {
    text: clip(t?.text, 300).trim(),
    done: !!t?.done,
    due: clip(t?.due, 20),
  };
}

export function normalizeItem(t) {
  const now = Date.now();
  const decisions = Array.isArray(t?.decisions)
    ? t.decisions.map((d) => clip(d, 500).trim()).filter(Boolean).slice(0, 40)
    : [];
  const todos = Array.isArray(t?.todos)
    ? t.todos.map(normalizeTodo).filter((x) => x.text).slice(0, 60)
    : [];
  return {
    id: String(t?.id || newId()),
    title: clip(t?.title, 120).trim(),
    date: /^\d{4}-\d{2}-\d{2}$/.test(String(t?.date || '')) ? t.date : todayStr(),
    vendor: clip(t?.vendor, 40).trim() || '기타',
    attendees: clip(t?.attendees, 200).trim(),
    body: clip(t?.body, 20000),
    aiTitle: clip(t?.aiTitle, 120).trim(),
    aiSummary: clip(t?.aiSummary, 3000).trim(),
    decisions,
    todos,
    notionUrl: /^https?:\/\//.test(String(t?.notionUrl || '')) ? clip(t.notionUrl, 600) : '',
    reikaNote: clip(t?.reikaNote, 500).trim(),
    status: ['pending', 'acked', 'done'].includes(t?.status) ? t.status : 'pending',
    createdAt: Number(t?.createdAt) || now,
    updatedAt: Number(t?.updatedAt) || now,
    deleted: !!t?.deleted,
    queued: !!t?.queued,
  };
}

export function newId() {
  const buf = new Uint8Array(8);
  crypto.getRandomValues(buf);
  let s = '';
  for (const b of buf) s += b.toString(36).padStart(2, '0');
  return `m_${Date.now().toString(36)}${s.slice(0, 6)}`;
}

/* ── 동기화 설정 { syncId, key } ── */
export function loadSync() {
  const v = read(k(K.sync), null);
  if (!v || !v.syncId || !v.key) return null;
  return v;
}

export function saveSync(cfg) {
  return write(k(K.sync), { ...cfg, savedAt: Date.now() });
}

export function clearSync() {
  try { localStorage.removeItem(k(K.sync)); } catch { /* noop */ }
}

/* ── 화면 설정 ── */
export function loadUi() {
  const v = read(k(K.ui), {}) || {};
  return {
    view: v.view === 'todos' ? 'todos' : 'meetings',
    filter: ['all', 'pending', 'acked', 'todo'].includes(v.filter) ? v.filter : 'all',
    vendor: typeof v.vendor === 'string' && v.vendor ? v.vendor : 'all',
    showDone: !!v.showDone,
  };
}

export function saveUi(patch) {
  return write(k(K.ui), { ...loadUi(), ...patch });
}

/* ── 테마 ── */
export function loadTheme() {
  const v = read(K.theme, null);
  return v === 'light' || v === 'dark' ? v : null;
}

export function saveTheme(theme) {
  return write(K.theme, theme);
}

/* ── 오프라인 큐에 남은 id 목록 ── */
export function loadQueue() {
  const v = read(k(K.queue), null);
  return Array.isArray(v?.ids) ? v.ids : [];
}

export function saveQueue(ids) {
  return write(k(K.queue), { v: 1, ids: Array.from(new Set(ids)) });
}
