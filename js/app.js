/* ===========================================================
   app.js — 회의록 · 미팅 노트
   · 회의 중 원문을 적고 저장 → 5분 안에 AI가 정리(요약·결정·할 일)·노션 반영
   · 이 기기에 먼저 저장(local-first) → 온라인일 때 암호화해 동기화
   =========================================================== */

import { newKey, looksLikeKey } from './crypto.js';
import * as store from './store.js';
import * as sync from './sync.js';

/* ── 업체 기본 목록 ── */
const DEFAULT_VENDORS = ['KMDLCS', '에그만', '오리노움', '포추아', '하우올드', '내부', '기타'];
const VENDOR_HUE = { KMDLCS: 226, 에그만: 34, 오리노움: 154, 포추아: 330, 하우올드: 268, 내부: 200, 기타: 214 };
const EXTRA_HUES = [226, 34, 154, 330, 268, 200, 12, 190, 92];

const STATUS = {
  pending: { label: '정리 대기', cls: 'st--pending' },
  acked: { label: '정리 완료', cls: 'st--acked' },
  done: { label: '정리 완료', cls: 'st--acked' },
};

/* 데모 전용(서버로 나가지 않음) */
const DAY = 86400000;
const DEMO_SAMPLES = [
  {
    title: 'KMDLCS 월요회의 — 베트남 바이어 · 포추아 가격',
    vendor: 'KMDLCS', attendees: '박진남 사장, 김대명 고문님',
    date: '2026-11-30', status: 'acked', ago: 26 * 60,
    aiTitle: 'KMDLCS 월요회의 — 베트남 바이어 초도 계약 · 포추아 가격 정리',
    aiSummary: '박진남 사장 베트남 바이어 건은 머리칼 초도 2만 불, 연간 개런티 10만 불로 진행하며 내년 3월 유통망이 갖춰질 전망. 금주 안에 상세계약 초안을 작성한다. 포추아는 판매가 12,900원, 오프라인가는 5,900원과 6,900원 사이에서 조정 중이며 용기 컬러를 바꿔 디자인을 다시 요청하기로 했다.',
    decisions: ['베트남 바이어 — 머리칼 초도 2만 불 / 연간 개런티 10만 불로 진행', '금주 내 상세계약 초안 작성 후 사장님께 보고', '포추아 오프라인가는 5,900원·6,900원 중 비교 후 확정', '용기 컬러 변경안으로 디자인 재요청'],
    todos: [
      { text: '베트남 바이어 상세계약 초안 작성', done: false, due: '2026-12-04' },
      { text: '포추아 용기 컬러 변경 디자인 요청', done: false, due: '' },
      { text: '포추아 오프라인 판매가 확정', done: true, due: '' },
    ],
    notionUrl: 'https://app.notion.com/p/demo-kmdlcs-monday',
    body: '박진남 사장 베트남 바이어\n머리칼 초도 2만불 / 연간 개런티 10만불\n내년 3월 유통이 갖춰질 것 같음\n금주 상세계약 초안 작성 예정\n호치민 아래 소도시\n\n포추아\n판매가 12900원, 오프라인가 5900원 vs 6900원\n용기 컬러 변경해서 디자인 요청\n포추아 캐릭터 시트',
  },
  {
    title: '',
    vendor: '에그만', attendees: '',
    date: '2026-11-29', status: 'pending', ago: 20 * 60,
    body: '에그만 12월 프로모션 회의\n특란 30구 묶음 3개 사면 1개 더 — 12/1~12/7\n상세페이지 첫 문장 "밤 10시 전 주문하면 내일 아침 도착" 테스트\n광고는 12월 2주부터 하루 3만원으로\n재고는 12월 5일까지 400판 확보 필요\n쿠팡 대비 가격은 그대로 유지',
  },
  {
    title: '오리노움 신제품 패키지 시안 2차',
    vendor: '오리노움', attendees: '손윤기 대표님, 디자인팀',
    date: '2026-11-27', status: 'acked', ago: 2 * DAY / 60000,
    aiTitle: '오리노움 신제품 패키지 시안 2차 — B안 확정, 인쇄 전 수정',
    aiSummary: '패키지 시안 2차에서 B안(무광 화이트 + 골드 라인)으로 확정. 인쇄 전 로고 여백을 1.5mm 늘리고 성분 표기 문구를 식약처 문안으로 교체하기로 했다. 시안 최종본은 다음 주 화요일까지 전달, 인쇄 발주는 12월 1주차.',
    decisions: ['패키지 시안 B안(무광 화이트 + 골드 라인)으로 확정', '로고 여백 1.5mm 확대, 성분 표기는 식약처 문안으로 교체', '인쇄 발주는 12월 1주차'],
    todos: [
      { text: '패키지 최종 시안 수정본 전달 (화요일)', done: true, due: '2026-12-01' },
      { text: '식약처 성분 표기 문안 확인', done: false, due: '2026-12-01' },
      { text: '인쇄 발주 견적 비교', done: false, due: '' },
    ],
    notionUrl: 'https://app.notion.com/p/demo-orino',
    body: '시안 2차 — B안 좋음 (무광 화이트 + 골드 라인)\n로고 여백 조금 더 (1.5mm)\n성분 표기 문구 식약처 문안으로\n최종본 화요일까지, 인쇄는 12월 1주차',
  },
  {
    title: '내부 — 12월 정산 일정',
    vendor: '내부', attendees: '본부장님',
    date: '2026-11-25', status: 'acked', ago: 5 * DAY / 60000,
    aiTitle: '내부 — 12월 정산·세금계산서 일정 정리',
    aiSummary: '12월 정산은 3일까지 마감하고 HMC·909 세금계산서를 12월 5일까지 발행한다. 김짠부 입금은 11월 30일 확인 후 정산서에 반영.',
    decisions: ['12월 정산 마감 12/3', 'HMC·909 세금계산서 12/5까지 발행', '김짠부 입금 11/30 확인 후 반영'],
    todos: [
      { text: 'HMC·909 세금계산서 발행', done: false, due: '2026-12-05' },
      { text: '김짠부 입금 확인 후 정산서 반영', done: true, due: '2026-11-30' },
    ],
    notionUrl: 'https://app.notion.com/p/demo-internal',
    body: '12월 정산 3일까지\nHMC·909 세금계산서 5일까지\n김짠부 입금 30일 확인',
  },
];

/* ── 상태 ── */
const S = {
  demo: false,
  cfg: null,
  items: [],
  ui: store.loadUi(),
  query: '',
  syncing: false,
  lastSync: 0,
  keyError: false,
  pushTimer: null,
  pollTimer: null,
  composerVendor: '기타',
  composerCustom: false,
};

const $ = (sel) => document.querySelector(sel);
const el = {};
[
  'topSub', 'btnTheme', 'btnMore', 'syncDot', 'syncText', 'demoChip', 'q', 'btnQClear',
  'viewTabs', 'nMeetings', 'nTodos', 'statusChips', 'nPending', 'nAcked', 'nTodo',
  'vendorChips', 'list', 'todoView', 'empty', 'emptyTitle', 'emptySub', 'btnNew',
  'gate', 'gateLink', 'gateErr', 'btnGateJoin', 'btnGateNew',
  'composer', 'composerForm', 'fTitle', 'fDate', 'fAttendees', 'fVendor', 'fVendorCustom',
  'fBody', 'bodyCount', 'btnMic', 'voiceHint', 'btnComposerCancel', 'btnComposerClose', 'btnSave',
  'detail', 'detailBody', 'settings', 'settingsStatus', 'myLink', 'joinLink', 'btnCopyLink',
  'btnJoin', 'btnSyncNow', 'btnFlush', 'queueN', 'vaultInfo', 'btnInstall', 'installHint',
  'btnCloseSettings', 'btnSettingsDone', 'toast',
].forEach((id) => { el[id] = document.getElementById(id); });

/* ── 작은 도구 ── */
const pad2 = (n) => String(n).padStart(2, '0');
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function hueOf(vendor) {
  if (VENDOR_HUE[vendor] != null) return VENDOR_HUE[vendor];
  let h = 0;
  for (const ch of String(vendor)) h = (h * 31 + ch.codePointAt(0)) % 9973;
  return EXTRA_HUES[h % EXTRA_HUES.length];
}

function vendorVars(vendor) {
  return `--h:${hueOf(vendor)}`;
}

function parseDay(str) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(str || ''));
  if (!m) return null;
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
}

function dayLabel(str) {
  const d = parseDay(str);
  if (!d) return '';
  const today = new Date();
  const t0 = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const diff = Math.round((t0 - d) / DAY);
  const wd = ['일', '월', '화', '수', '목', '금', '토'][d.getDay()];
  const base = `${d.getMonth() + 1}.${pad2(d.getDate())}`;
  if (diff === 0) return `오늘 ${base}`;
  if (diff === 1) return `어제 ${base}`;
  if (d.getFullYear() !== today.getFullYear()) return `${d.getFullYear()}.${base}`;
  return `${base} (${wd})`;
}

function fmtDue(str) {
  const d = parseDay(str);
  if (!d) return '';
  return `${d.getMonth() + 1}/${pad2(d.getDate())}`;
}

let toastTimer = null;
function toast(msg) {
  el.toast.textContent = msg;
  el.toast.classList.add('is-on');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.toast.classList.remove('is-on'), 2400);
}

function setSync(state, text) {
  el.syncDot.className = `sync__dot${state ? ` is-${state}` : ''}`;
  el.syncText.textContent = text;
  if (el.settingsStatus) el.settingsStatus.textContent = text;
}

/* ── 링크/보관함 ── */
function credsFromUrl() {
  const p = new URLSearchParams(location.search);
  const h = new URLSearchParams(location.hash.replace(/^#/, ''));
  return { syncId: p.get('sync'), key: h.get('k'), demo: p.get('demo') === '1' };
}

function parseLink(text) {
  const s = String(text || '').trim();
  if (!s) return null;
  const mKey = s.match(/[#&?]k=([A-Za-z0-9_-]{20,})/) || (looksLikeKey(s) ? [null, s] : null);
  if (!mKey) return null;
  const key = mKey[1];
  if (!looksLikeKey(key)) return null;
  const mSync = s.match(/[?&]sync=([A-Za-z0-9_.~%-]+)/);
  if (!mSync) return null;
  return { syncId: decodeURIComponent(mSync[1]), key };
}

function newSyncId() {
  const buf = new Uint8Array(9);
  crypto.getRandomValues(buf);
  let s = '';
  for (const b of buf) s += b.toString(36).padStart(2, '0');
  return `mn${s.slice(0, 14)}`;
}

const appUrl = () => location.href.split('#')[0].split('?')[0];

/* ── 저장/정리 ── */
const persist = () => store.saveItems(S.items);

const undoneTodos = (it) => (it.todos || []).filter((t) => !t.done).length;

function visibleMeetings() {
  const q = S.query.trim().toLowerCase();
  return S.items
    .filter((i) => !i.deleted)
    .filter((i) => {
      if (S.ui.filter === 'pending') return i.status === 'pending';
      if (S.ui.filter === 'acked') return i.status === 'acked' || i.status === 'done';
      if (S.ui.filter === 'todo') return undoneTodos(i) > 0;
      return true;
    })
    .filter((i) => S.ui.vendor === 'all' || i.vendor === S.ui.vendor)
    .filter((i) => (q ? haystack(i).includes(q) : true))
    .sort((a, b) => (b.date || '').localeCompare(a.date || '') || b.createdAt - a.createdAt);
}

function haystack(it) {
  return [
    it.title, it.aiTitle, it.vendor, it.attendees, it.body, it.aiSummary, it.reikaNote,
    ...(it.decisions || []), ...(it.todos || []).map((t) => t.text), it.date,
  ].join(' ').toLowerCase();
}

const displayTitle = (it) => it.title || it.aiTitle || (it.body || '').split('\n').find((l) => l.trim())?.trim().slice(0, 60) || '제목 없는 회의';

/* ── 그리기 ── */
function cardHtml(it) {
  const st = STATUS[it.status] || STATUS.pending;
  const left = undoneTodos(it);
  const total = (it.todos || []).length;
  const ai = !it.title && it.aiTitle;
  const preview = it.aiSummary || it.body.replace(/\n+/g, ' ').trim();
  return `
    <li class="card" data-id="${esc(it.id)}" data-h="${hueOf(it.vendor)}" style="${vendorVars(it.vendor)}"
        role="button" tabindex="0" aria-label="${esc(displayTitle(it))} 상세 보기">
      <div class="card__head">
        <span class="vbadge">${esc(it.vendor)}</span>
        <span class="card__date">${esc(dayLabel(it.date))}</span>
        <span class="st ${st.cls}">${st.label}</span>
      </div>
      <h3 class="card__title">${esc(displayTitle(it))}${ai ? '<span class="ai">AI 제목</span>' : ''}</h3>
      ${preview ? `<p class="card__sum${it.aiSummary ? '' : ' card__sum--raw'}">${esc(preview)}</p>` : ''}
      <div class="card__foot">
        ${total
          ? `<span class="tchip ${left ? 'is-left' : 'is-all-done'}">${left ? `☐ 할 일 ${left}` : '✓ 할 일 완료'}</span>`
          : (it.status === 'pending' ? '<span class="tchip">AI 정리 대기</span>' : '')}
        ${it.queued ? '<span class="tchip is-queued">전송 대기</span>' : ''}
        <span class="card__spacer"></span>
        ${it.notionUrl ? `<a class="notionlink" href="${esc(it.notionUrl)}" target="_blank" rel="noopener">노션 ↗</a>` : ''}
      </div>
    </li>`;
}

function todoGroupsHtml() {
  const q = S.query.trim().toLowerCase();
  const meetings = S.items
    .filter((i) => !i.deleted && (i.todos || []).length)
    .filter((i) => S.ui.vendor === 'all' || i.vendor === S.ui.vendor)
    .filter((i) => (q ? haystack(i).includes(q) : true))
    .sort((a, b) => (b.date || '').localeCompare(a.date || '') || b.createdAt - a.createdAt);

  return meetings.map((it) => {
    const rows = it.todos
      .map((t, idx) => ({ ...t, idx }))
      .filter((t) => (S.ui.showDone ? true : !t.done));
    if (!rows.length) return '';
    const left = undoneTodos(it);
    return `
      <div class="tgroup" data-id="${esc(it.id)}">
        <button type="button" class="tgroup__head" data-open="${esc(it.id)}">
          <span class="vbadge" style="${vendorVars(it.vendor)}">${esc(it.vendor)}</span>
          <span class="tgroup__title">${esc(displayTitle(it))}</span>
          <span class="tgroup__n">${left ? `${left} 남음` : '완료'}</span>
          <span class="tgroup__meta">${esc(dayLabel(it.date))}</span>
        </button>
        <ul class="tlist">
          ${rows.map((t) => `
            <li class="todo${t.done ? ' is-done' : ''}" data-id="${esc(it.id)}" data-idx="${t.idx}">
              <label>
                <input type="checkbox" ${t.done ? 'checked' : ''} data-todo-id="${esc(it.id)}" data-todo-idx="${t.idx}"
                       aria-label="${esc(t.text)}">
                <span class="todo__text">${esc(t.text)}</span>
                ${t.due ? `<em class="todo__due">${esc(fmtDue(t.due))}</em>` : ''}
              </label>
            </li>`).join('')}
        </ul>
      </div>`;
  }).join('');
}

function renderChips() {
  const all = S.items.filter((i) => !i.deleted);
  el.nMeetings.textContent = String(all.length);
  el.nPending.textContent = String(all.filter((i) => i.status === 'pending').length);
  el.nAcked.textContent = String(all.filter((i) => i.status === 'acked' || i.status === 'done').length);
  el.nTodo.textContent = String(all.filter((i) => undoneTodos(i) > 0).length);
  el.nTodos.textContent = String(all.reduce((n, i) => n + undoneTodos(i), 0));

  el.statusChips.querySelectorAll('.chip').forEach((b) => {
    b.classList.toggle('is-on', b.dataset.filter === S.ui.filter);
  });

  const vendors = ['all', ...DEFAULT_VENDORS];
  for (const it of all) if (!vendors.includes(it.vendor)) vendors.push(it.vendor);
  el.vendorChips.innerHTML = vendors.map((v) => {
    const on = S.ui.vendor === v;
    if (v === 'all') {
      return `<button type="button" class="chip${on ? ' is-on' : ''}" data-vendor="all">전체 업체</button>`;
    }
    return `<button type="button" class="chip${on ? ' is-on' : ''}" data-vendor="${esc(v)}"
      style="--h:${hueOf(v)}">${esc(v)}</button>`;
  }).join('');

  el.viewTabs.querySelectorAll('.vtab').forEach((b) => {
    const on = b.dataset.view === S.ui.view;
    b.classList.toggle('is-on', on);
    b.setAttribute('aria-selected', on ? 'true' : 'false');
  });
}

function render() {
  renderChips();
  const meetingsMode = S.ui.view === 'meetings';
  el.list.hidden = !meetingsMode;
  el.todoView.hidden = meetingsMode;

  let hasRows = false;
  if (meetingsMode) {
    const rows = visibleMeetings();
    hasRows = rows.length > 0;
    el.list.innerHTML = rows.map(cardHtml).join('');
  } else {
    const bars = `<div class="todos__bar">
        <span>${el.nTodos.textContent}개 남았어요</span>
        <label class="switch"><input type="checkbox" id="showDone" ${S.ui.showDone ? 'checked' : ''}> 완료한 할 일도 보기</label>
      </div>`;
    const html = todoGroupsHtml();
    hasRows = html.trim().length > 0;
    el.todoView.innerHTML = bars + (html || '');
  }

  el.empty.hidden = hasRows;
  if (!hasRows) {
    const all = S.items.filter((i) => !i.deleted);
    if (S.keyError) {
      el.emptyTitle.textContent = '열쇠가 맞지 않아요';
      el.emptySub.textContent = '링크의 #k= 열쇠가 이 보관함의 것이 아니어서 내용을 풀 수 없어요.';
    } else if (S.query) {
      el.emptyTitle.textContent = '검색 결과가 없어요';
      el.emptySub.textContent = `‘${S.query}’ 로 찾은 ${meetingsMode ? '회의록' : '할 일'}이 없습니다.`;
    } else if (meetingsMode && !all.length) {
      el.emptyTitle.textContent = '아직 회의록이 없어요';
      el.emptySub.innerHTML = '회의가 끝나면 아래 <b>+ 새 회의록</b>으로 적어두세요. AI가 요약과 할 일을 뽑아 노션에 남깁니다.';
    } else if (!meetingsMode) {
      el.emptyTitle.textContent = '할 일이 없어요';
      el.emptySub.textContent = all.length ? '정리된 회의록에 아직 할 일이 없거나, 모두 끝냈습니다.' : '회의록을 저장하면 AI가 할 일을 뽑아 여기에 모아둡니다.';
    } else {
      el.emptyTitle.textContent = '이 조건에 맞는 회의록이 없어요';
      el.emptySub.textContent = '위에서 다른 상태나 업체를 골라보세요.';
    }
  }
  updateQueueLabel();
}

function updateQueueLabel() {
  const n = S.items.filter((i) => i.queued && !i.deleted).length;
  if (!el.queueN) return;
  el.queueN.textContent = String(n);
  el.btnFlush.disabled = n === 0;
}

/* ── 동기화 ── */
function schedulePush(delay = 400) {
  if (S.demo || !S.cfg) return;
  clearTimeout(S.pushTimer);
  S.pushTimer = setTimeout(() => { pushNow(); }, delay);
}

async function pushNow() {
  if (!S.cfg || S.demo || S.syncing) return;
  const batch = S.items.filter((i) => i.queued);
  if (!batch.length) return;
  S.syncing = true;
  let sent = 0;
  let failed = false;
  try {
    for (const it of batch) {
      try {
        const stamp = await pushOne(it);
        const cur = S.items.find((x) => x.id === it.id);
        if (cur && cur.updatedAt === stamp) cur.queued = false;
        sent += 1;
      } catch {
        failed = true;
        break;
      }
    }
    persist();
    S.lastSync = Date.now();
    if (failed) {
      setSync('err', navigator.onLine ? '동기화 실패 · 이 기기에 남아 있어요' : '오프라인 · 이 기기에 남아 있어요');
    } else {
      setSync('ok', '암호화해 저장됨 · 방금');
      if (sent) updateQueueHint();
    }
    render();
    if (S.items.some((i) => i.queued) && !failed) schedulePush(600);
  } finally {
    S.syncing = false;
  }
  store.saveQueue(S.items.filter((i) => i.queued && !i.deleted).map((i) => i.id));
}

function updateQueueHint() {
  const n = S.items.filter((i) => i.queued && !i.deleted).length;
  if (n) setSync('wait', `보낼 회의록 ${n}건 · 연결되면 올려둘게요`);
}

/**
 * 다른 기기나 AI(CLI ack)가 먼저 고쳤으면 그 본문을 기준으로 삼고
 * 이 기기에서 바꾼 것(할 일 체크·삭제)만 얼혀 넣는다.
 * 그대로 올리면 방금 도착한 AI 정리본을 덮어버리거나, 같은 회의록을
 * 다시 '정리 대기'로 되돌려 노션 페이지가 두 번 만들어질 수 있다.
 */
function mergeRemoteInto(local, remote) {
  const base = store.normalizeItem({ ...remote, queued: true });
  if (local.todos.length && base.todos.length === local.todos.length) {
    base.todos = base.todos.map((t, idx) => (
      local.todos[idx].text === t.text ? { ...t, done: local.todos[idx].done } : t
    ));
  }
  if (local.deleted) base.deleted = true;
  base.queued = true;
  base.updatedAt = Math.max(Date.now(), (remote.updatedAt || 0) + 1);
  Object.assign(local, base);
  persist();
}

/** 한 건 올리기 — 올리기 직전에 서버 상태를 확인한다 */
async function pushOne(it) {
  let stamp = it.updatedAt;
  try {
    const remote = await sync.fetchItem(S.cfg, it.id);
    if (remote && (remote.updatedAt || 0) > (it.updatedAt || 0)) mergeRemoteInto(it, remote);
    stamp = it.updatedAt;
  } catch { /* 확인만 실패하면 그대로 올린다 */ }
  await sync.pushItem(S.cfg, it);
  return stamp;
}

function mergeRemote(remote) {
  const local = new Map(S.items.map((i) => [i.id, i]));
  const remoteIds = new Set();
  let pushNeeded = false;

  for (const r of remote) {
    remoteIds.add(r.id);
    const l = local.get(r.id);
    if (!l) {
      local.set(r.id, store.normalizeItem({ ...r, queued: false }));
    } else if ((r.updatedAt || 0) > (l.updatedAt || 0)) {
      if (l.queued) {
        // 아직 못 올린 이 기기 변경이 있다 — 원격 본문 + 이 기기 변경으로 합친 뒤 올린다
        mergeRemoteInto(l, r);
        pushNeeded = true;
      } else {
        local.set(r.id, store.normalizeItem({ ...r, queued: false }));
      }
    } else if ((l.updatedAt || 0) > (r.updatedAt || 0)) {
      pushNeeded = true;
    }
  }
  for (const l of S.items) {
    if (remoteIds.has(l.id)) continue;
    // 서버에 없는(아직 못 올린) 이 기기 기록은 다시 올린다
    pushNeeded = true;
    l.queued = true;
  }
  S.items = Array.from(local.values());
  return pushNeeded;
}

async function pullNow({ announce = false } = {}) {
  if (!S.cfg || S.demo || S.syncing) return;
  S.syncing = true;
  setSync('wait', '불러오는 중…');
  const openId = el.detail.open ? el.detail.dataset.id : null;
  const beforeStamp = openId ? (S.items.find((i) => i.id === openId) || {}).updatedAt || 0 : 0;
  try {
    const remote = await sync.fetchItems(S.cfg);
    S.keyError = false;
    const pushNeeded = mergeRemote(remote);
    persist();
    S.lastSync = Date.now();
    render();
    setSync('ok', remote.length ? `불러옴 · 회의록 ${S.items.filter((i) => !i.deleted).length}건` : '연결됨 · 아직 서버에 회의록이 없어요');
    if (pushNeeded || S.items.some((i) => i.queued)) schedulePush(150);
    // 보고 있던 상세가 다른 기기/AI 로 바뀌었으면 그 자리에서 새로 그린다
    if (openId) {
      const now = S.items.find((i) => i.id === openId);
      if (!now || now.deleted) closeDetail();
      else if (now.updatedAt !== beforeStamp) openDetail(openId);
    }
  } catch (e) {
    if (e.code === 'key') {
      S.keyError = true;
      setSync('err', '열쇠가 맞지 않아 이 보관함을 열 수 없어요');
      render();
    } else {
      setSync('err', navigator.onLine ? '불러오기 실패 · 이 기기 기록은 그대로예요' : '오프라인 · 이 기기에 남아 있어요');
    }
    if (announce) toast('지금은 서버에 닿지 않아요');
  } finally {
    S.syncing = false;
  }
}

/* ── 회의록 조작 ── */
function saveMeeting(data) {
  const now = Date.now();
  const it = store.normalizeItem({
    title: data.title,
    date: data.date || store.todayStr(),
    vendor: data.vendor || '기타',
    attendees: data.attendees,
    body: data.body,
    status: 'pending',
    createdAt: now,
    updatedAt: now,
  });
  if (S.cfg && !S.demo) it.queued = true;
  S.items.unshift(it);
  persist();
  S.ui.filter = 'all';
  S.ui.vendor = 'all';
  render();
  schedulePush();
  return it;
}

function touch(it) {
  it.updatedAt = Date.now();
  if (S.cfg && !S.demo) it.queued = true;
  persist();
  schedulePush();
}

function toggleTodo(id, idx, done) {
  const it = S.items.find((x) => x.id === id);
  if (!it || !it.todos[idx]) return;
  it.todos[idx].done = done;
  touch(it);
  render();
  if (el.detail.open && el.detail.dataset.id === id) openDetail(id);
}

function removeItem(id) {
  const it = S.items.find((x) => x.id === id);
  if (!it) return;
  it.deleted = true;
  it.updatedAt = Date.now();
  if (S.cfg && !S.demo) it.queued = true;
  persist();
  render();
  schedulePush();
  toast('회의록을 지웠어요');
}

/* ── 테마 ── */
function applyTheme(theme, { save = true } = {}) {
  document.documentElement.dataset.theme = theme;
  el.btnTheme.setAttribute('aria-label', theme === 'dark' ? '라이트 모드로 전환' : '다크 모드로 전환');
  el.btnTheme.title = theme === 'dark' ? '라이트 모드' : '다크 모드';
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', theme === 'dark' ? '#0a0c11' : '#f6f5f1');
  if (save) store.saveTheme(theme);
}

/* ── 작성 시트 ── */
function vendorPickHtml() {
  const all = new Set(DEFAULT_VENDORS);
  for (const it of S.items) if (!it.deleted) all.add(it.vendor);
  const extra = [...all].filter((v) => !DEFAULT_VENDORS.includes(v));
  const list = [...DEFAULT_VENDORS, ...extra];
  return list.map((v) => `
    <button type="button" class="chip" data-vendor="${esc(v)}" style="--h:${hueOf(v)}" aria-pressed="${!S.composerCustom && S.composerVendor === v}">${esc(v)}</button>
  `).join('') + `
    <button type="button" class="chip" data-vendor="__custom" aria-pressed="${S.composerCustom}">＋ 직접 입력</button>`;
}

function renderVendorPick() {
  el.fVendor.innerHTML = vendorPickHtml();
  if (S.composerCustom) {
    el.fVendorCustom.hidden = false;
    if (document.activeElement !== el.fVendorCustom) el.fVendorCustom.value = S.composerVendor === '기타' ? '' : S.composerVendor;
  } else {
    el.fVendorCustom.hidden = true;
  }
}

function openComposer() {
  el.fTitle.value = '';
  el.fAttendees.value = '';
  el.fBody.value = '';
  el.fDate.value = store.todayStr();
  el.bodyCount.textContent = '0자';
  if (!S.composerVendor) S.composerVendor = '기타';
  S.composerCustom = !DEFAULT_VENDORS.includes(S.composerVendor);
  renderVendorPick();
  stopVoice();
  if (typeof el.composer.showModal === 'function') el.composer.showModal();
  else el.composer.setAttribute('open', '');
  setTimeout(() => el.fTitle.focus({ preventScroll: true }), 80);
}

function closeComposer() {
  stopVoice();
  if (el.composer.open) el.composer.close();
  else el.composer.removeAttribute('open');
}

function submitComposer(e) {
  if (e) e.preventDefault();
  const body = el.fBody.value.trim();
  if (!body) {
    toast('회의 내용을 먼저 적어주세요');
    el.fBody.focus();
    return;
  }
  const vendor = (S.composerCustom ? el.fVendorCustom.value.trim() : S.composerVendor) || '기타';
  saveMeeting({
    title: el.fTitle.value.trim(),
    date: el.fDate.value || store.todayStr(),
    vendor,
    attendees: el.fAttendees.value.trim(),
    body,
  });
  closeComposer();
  toast(S.cfg && !S.demo ? '저장했어요 · 5분 안에 AI가 정리할게요' : '저장했어요 · 이 기기에 보관');
}

/* ── 상세 시트 ── */
function openDetail(id) {
  const it = S.items.find((x) => x.id === id);
  if (!it || it.deleted) return;
  const st = STATUS[it.status] || STATUS.pending;
  const left = undoneTodos(it);
  const total = (it.todos || []).length;
  el.detail.dataset.id = id;
  el.detailBody.innerHTML = `
    <div class="sheet__grip" aria-hidden="true"></div>
    <header class="detail__head">
      <span class="vbadge" style="${vendorVars(it.vendor)}">${esc(it.vendor)}</span>
      <span class="card__date">${esc(dayLabel(it.date))}</span>
      <span class="st ${st.cls}">${st.label}</span>
      <button type="button" class="iconbtn iconbtn--sm" id="btnDetailClose" aria-label="닫기" style="margin-left:auto">✕</button>
    </header>
    <h2 class="detail__title" id="detailTitle">${esc(displayTitle(it))}</h2>
    <p class="detail__meta">
      ${it.attendees ? `참석 ${esc(it.attendees)} · ` : ''}${esc(it.date)}${it.aiTitle && it.title ? ` · <span>AI 제목: ${esc(it.aiTitle)}</span>` : ''}
    </p>

    <div class="detail__actions">
      ${it.notionUrl ? `<a class="btn btn--primary btn--sm" href="${esc(it.notionUrl)}" target="_blank" rel="noopener">노션에서 열기 ↗</a>` : ''}
      ${it.status === 'pending' ? '<span class="tchip is-left">AI 정리 대기 중 · 5분 간격</span>' : ''}
      ${total ? `<span class="tchip ${left ? 'is-left' : 'is-all-done'}">${left ? `할 일 ${left}개 남음` : '할 일 모두 완료'}</span>` : ''}
    </div>

    ${it.aiSummary ? `<section class="block block--summary">
      <h3 class="block__title">AI 핵심 요약</h3>
      <p class="block__p">${esc(it.aiSummary)}</p>
    </section>` : ''}

    ${(it.decisions || []).length ? `<section class="block">
      <h3 class="block__title">주요 논의 · 결정사항 <span>${it.decisions.length}</span></h3>
      <ul class="decisions">${it.decisions.map((d) => `<li>${esc(d)}</li>`).join('')}</ul>
    </section>` : ''}

    ${(it.todos || []).length ? `<section class="block detail">
      <h3 class="block__title">할 일 <span>${total - left}/${total} 완료</span></h3>
      <ul class="tlist">
        ${it.todos.map((t, idx) => `
          <li class="todo${t.done ? ' is-done' : ''}" data-id="${esc(it.id)}" data-idx="${idx}">
            <label>
              <input type="checkbox" ${t.done ? 'checked' : ''} data-todo-id="${esc(it.id)}" data-todo-idx="${idx}">
              <span class="todo__text">${esc(t.text)}</span>
              ${t.due ? `<em class="todo__due">${esc(fmtDue(t.due))}</em>` : ''}
            </label>
          </li>`).join('')}
      </ul>
    </section>` : ''}

    ${it.reikaNote ? `<p class="note"><b>레이카</b>${esc(it.reikaNote)}</p>` : ''}

    <details class="raw">
      <summary>회의 원문 보기 · ${it.body.length}자</summary>
      <p class="raw__text">${esc(it.body)}</p>
    </details>

    <div class="detail__foot">
      <button type="button" class="danger" id="btnDelete" data-arm="0">삭제</button>
      <span class="card__spacer"></span>
      <button type="button" class="btn btn--sm" id="btnDetailClose2">닫기</button>
    </div>
  `;
  if (typeof el.detail.showModal === 'function') {
    if (!el.detail.open) el.detail.showModal();
  } else el.detail.setAttribute('open', '');
}

function closeDetail() {
  if (el.detail.open) el.detail.close();
  else el.detail.removeAttribute('open');
}

/* ── 열쇠 없음 ── */
function showGate() {
  el.gate.hidden = false;
  el.gateLink.value = '';
  el.gateErr.hidden = true;
  setTimeout(() => el.gateLink.focus(), 60);
}
const hideGate = () => { el.gate.hidden = true; };

function startVault(cfg) {
  S.cfg = cfg;
  store.saveSync(cfg);
  const url = new URL(location.href);
  url.searchParams.set('sync', cfg.syncId);
  url.searchParams.delete('demo');
  url.hash = `k=${cfg.key}`;
  location.replace(url.toString());
}

/* ── 설정 ── */
function openSettings() {
  if (S.cfg) {
    el.myLink.value = sync.linkFor(appUrl(), S.cfg.syncId, S.cfg.key);
    el.vaultInfo.textContent = `보관함 ${S.cfg.syncId} · AES-256-GCM · 열쇠는 이 링크에만 있어요`;
  } else {
    el.myLink.value = '이 기기에 보관함이 없어요';
    el.vaultInfo.textContent = '아직 동기화 보관함이 없어요. 회의록은 이 기기에만 쌓입니다.';
  }
  el.joinLink.value = '';
  updateQueueLabel();
  if (typeof el.settings.showModal === 'function') el.settings.showModal();
  else el.settings.setAttribute('open', '');
}

/* ── 음성 받아쓰기 (Web Speech API) ── */
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
const V = { recog: null, listening: false, intent: false, base: '', pending: '' };

function setupVoice() {
  if (!SR) return;
  el.btnMic.hidden = false;
  el.btnMic.addEventListener('click', () => {
    if (V.listening || V.intent) {
      V.intent = false;
      if (V.recog) { try { V.recog.stop(); } catch { /* noop */ } }
      V.listening = false;
      el.btnMic.setAttribute('aria-pressed', 'false');
      el.voiceHint.textContent = '🎤 를 누르면 말로 받아쓰기 · Enter는 줄바꿈';
      return;
    }
    startVoice();
  });
}

function startVoice() {
  try { V.recog = new SR(); } catch { toast('음성 입력을 열 수 없어요'); return; }
  V.recog.lang = 'ko-KR';
  V.recog.interimResults = true;
  V.recog.continuous = true;
  V.recog.maxAlternatives = 1;
  V.base = el.fBody.value;
  V.pending = '';
  V.intent = true;

  V.recog.onstart = () => {
    V.listening = true;
    el.btnMic.setAttribute('aria-pressed', 'true');
    el.voiceHint.textContent = '듣고 있어요… 말이 끝나면 자동으로 원문에 붙습니다 (다시 누르면 멈춤)';
  };
  V.recog.onresult = (e) => {
    let finalText = '';
    let interim = '';
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const r = e.results[i];
      if (r.isFinal) finalText += r[0].transcript;
      else interim += r[0].transcript;
    }
    if (finalText) {
      V.base = V.base ? `${V.base.replace(/\s+$/, '')} ${finalText.trim()}` : finalText.trim();
    }
    V.pending = interim.trim();
    el.fBody.value = V.pending ? `${V.base} ${V.pending}`.trim() : V.base;
    el.bodyCount.textContent = `${el.fBody.value.length}자`;
  };
  V.recog.onerror = (e) => {
    const msg = e.error === 'not-allowed' ? '마이크 권한이 필요해요'
      : e.error === 'no-speech' ? '말이 들리지 않았어요 · 다시 눌러주세요'
        : '음성 인식이 잠시 멈췄어요';
    if (e.error !== 'no-speech') { V.intent = false; toast(msg); }
  };
  V.recog.onend = () => {
    V.listening = false;
    el.btnMic.setAttribute('aria-pressed', 'false');
    el.voiceHint.textContent = '🎤 를 누르면 말로 받아쓰기 · Enter는 줄바꿈';
    // 마지막으로 듣던 말(중간 결과)도 버리지 않고 원문에 붙인다
    if (V.pending) {
      V.base = V.base ? `${V.base.replace(/\s+$/, '')} ${V.pending}` : V.pending;
      V.pending = '';
    }
    el.fBody.value = V.base;
    el.bodyCount.textContent = `${el.fBody.value.length}자`;
    if (V.intent) {
      setTimeout(() => { if (V.intent && !V.listening && el.composer.open) startVoice(); }, 300);
    }
  };
  try { V.recog.start(); } catch { toast('음성 입력을 시작하지 못했어요'); }
}

function stopVoice() {
  V.intent = false;
  if (V.recog) { try { V.recog.stop(); } catch { /* noop */ } }
  V.listening = false;
  if (el.btnMic) el.btnMic.setAttribute('aria-pressed', 'false');
  if (el.voiceHint) el.voiceHint.textContent = '🎤 를 누르면 말로 받아쓰기 · Enter는 줄바꿈';
}

/* ── 이벤트 ── */
function wire() {
  el.btnTheme.addEventListener('click', () => {
    applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
  });

  el.btnMore.addEventListener('click', openSettings);
  el.btnCloseSettings.addEventListener('click', () => el.settings.close());
  el.btnSettingsDone.addEventListener('click', () => el.settings.close());

  el.btnNew.addEventListener('click', openComposer);
  el.btnComposerClose.addEventListener('click', closeComposer);
  el.btnComposerCancel.addEventListener('click', closeComposer);
  el.composerForm.addEventListener('submit', submitComposer);
  el.composer.addEventListener('cancel', () => stopVoice());

  el.fBody.addEventListener('input', () => { el.bodyCount.textContent = `${el.fBody.value.length}자`; });
  el.fBody.addEventListener('keydown', (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); submitComposer(); }
  });

  el.fVendor.addEventListener('click', (e) => {
    const b = e.target.closest('.chip');
    if (!b) return;
    const v = b.dataset.vendor;
    if (v === '__custom') {
      S.composerCustom = true;
      renderVendorPick();
      el.fVendorCustom.focus();
      return;
    }
    S.composerCustom = false;
    S.composerVendor = v;
    renderVendorPick();
  });
  el.fVendorCustom.addEventListener('input', () => {
    S.composerVendor = el.fVendorCustom.value.trim() || '기타';
  });

  el.q.addEventListener('input', () => {
    S.query = el.q.value;
    el.btnQClear.hidden = !S.query;
    render();
  });
  el.btnQClear.addEventListener('click', () => {
    el.q.value = '';
    S.query = '';
    el.btnQClear.hidden = true;
    render();
    el.q.focus();
  });

  el.viewTabs.addEventListener('click', (e) => {
    const b = e.target.closest('.vtab');
    if (!b) return;
    S.ui.view = b.dataset.view;
    store.saveUi({ view: S.ui.view });
    render();
  });

  el.statusChips.addEventListener('click', (e) => {
    const b = e.target.closest('.chip');
    if (!b) return;
    S.ui.filter = b.dataset.filter;
    store.saveUi({ filter: S.ui.filter });
    render();
  });

  el.vendorChips.addEventListener('click', (e) => {
    const b = e.target.closest('.chip');
    if (!b) return;
    S.ui.vendor = b.dataset.vendor || 'all';
    store.saveUi({ vendor: S.ui.vendor });
    render();
  });

  el.list.addEventListener('click', (e) => {
    if (e.target.closest('.notionlink')) return;
    const card = e.target.closest('.card');
    if (!card) return;
    openDetail(card.dataset.id);
  });
  el.list.addEventListener('keydown', (e) => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const card = e.target.closest('.card');
    if (!card) return;
    e.preventDefault();
    openDetail(card.dataset.id);
  });

  el.todoView.addEventListener('click', (e) => {
    const box = e.target.closest('input[type="checkbox"]');
    if (box) {
      toggleTodo(box.dataset.todoId, Number(box.dataset.todoIdx), box.checked);
      return;
    }
    const head = e.target.closest('[data-open]');
    if (head) openDetail(head.dataset.open);
  });
  el.todoView.addEventListener('change', (e) => {
    if (e.target.id !== 'showDone') return;
    S.ui.showDone = e.target.checked;
    store.saveUi({ showDone: S.ui.showDone });
    render();
  });

  el.detailBody.addEventListener('click', (e) => {
    if (e.target.closest('#btnDetailClose') || e.target.closest('#btnDetailClose2')) { closeDetail(); return; }
    const box = e.target.closest('input[type="checkbox"]');
    if (box) { toggleTodo(box.dataset.todoId, Number(box.dataset.todoIdx), box.checked); return; }
    const del = e.target.closest('#btnDelete');
    if (del) {
      if (del.dataset.arm === '1') {
        const id = el.detail.dataset.id;
        closeDetail();
        removeItem(id);
      } else {
        del.dataset.arm = '1';
        del.textContent = '한 번 더 누르면 지워요';
        setTimeout(() => {
          if (del.isConnected) { del.dataset.arm = '0'; del.textContent = '삭제'; }
        }, 3500);
      }
    }
  });

  el.gateLink.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); el.btnGateJoin.click(); }
  });
  el.btnGateJoin.addEventListener('click', () => {
    const cfg = parseLink(el.gateLink.value);
    if (!cfg) { el.gateErr.hidden = false; return; }
    startVault(cfg);
  });
  el.btnGateNew.addEventListener('click', () => {
    startVault({ syncId: newSyncId(), key: newKey() });
  });

  el.btnCopyLink.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(el.myLink.value);
      toast('링크를 복사했어요');
    } catch {
      el.myLink.select();
      toast('길게 눌러 복사해 주세요');
    }
  });

  el.btnJoin.addEventListener('click', () => {
    const cfg = parseLink(el.joinLink.value);
    if (!cfg) { toast('링크에 #k= 열쇠가 없어요'); return; }
    el.settings.close();
    startVault(cfg);
  });

  el.btnSyncNow.addEventListener('click', async () => {
    await pullNow({ announce: true });
    await pushNow();
    toast('동기화했어요');
  });
  el.btnFlush.addEventListener('click', () => { pushNow(); });

  window.addEventListener('online', () => {
    setSync('wait', '다시 연결됐어요 · 동기화 중…');
    pullNow().then(() => { if (S.items.some((i) => i.queued)) pushNow(); });
  });
  window.addEventListener('offline', () => setSync('err', '오프라인 · 이 기기에 남아 있어요'));

  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible' && S.cfg && !S.demo) pullNow();
  });

  let installEvent = null;
  window.addEventListener('beforeinstallprompt', (e) => {
    e.preventDefault();
    installEvent = e;
    el.btnInstall.hidden = false;
    el.installHint.hidden = true;
  });
  el.btnInstall.addEventListener('click', async () => {
    if (!installEvent) return;
    installEvent.prompt();
    try { await installEvent.userChoice; } catch { /* noop */ }
    installEvent = null;
    el.btnInstall.hidden = true;
    el.installHint.hidden = false;
  });
}

/* ── 시작 ── */
function seedDemo() {
  const now = Date.now();
  return DEMO_SAMPLES.map((s, i) => store.normalizeItem({
    id: `demo_${i + 1}`,
    title: s.title || '',
    date: s.date || store.todayStr(),
    vendor: s.vendor,
    attendees: s.attendees || '',
    body: s.body || '',
    aiTitle: s.aiTitle || '',
    aiSummary: s.aiSummary || '',
    decisions: s.decisions || [],
    todos: s.todos || [],
    notionUrl: s.notionUrl || '',
    status: s.status || 'pending',
    createdAt: now - (s.ago || 60) * 60000,
    updatedAt: now - (s.ago || 60) * 60000 + 60000,
  }));
}

async function boot() {
  const creds = credsFromUrl();
  S.demo = creds.demo;
  if (S.demo) {
    store.setNamespace('demo');
    el.demoChip.hidden = false;
    el.topSub.textContent = '데모 화면이에요';
  }

  const systemDark = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
  applyTheme(store.loadTheme() || (systemDark ? 'dark' : 'light'), { save: false });
  S.ui = store.loadUi();

  if (!S.demo) {
    if (creds.key && creds.syncId && looksLikeKey(creds.key)) {
      S.cfg = { syncId: creds.syncId, key: creds.key };
      store.saveSync(S.cfg);
    } else {
      S.cfg = store.loadSync();
    }
  }

  S.items = store.loadItems();
  if (S.demo && S.items.length === 0) {
    S.items = seedDemo();
    persist();
  }
  if (S.demo) setSync('ok', '데모 · 이 기기에만 저장돼요');

  el.fDate.value = store.todayStr();
  renderVendorPick();
  wire();
  setupVoice();
  render();

  if (!S.demo && !S.cfg) {
    showGate();
    setSync('', '열쇠를 기다리는 중');
  } else if (!S.demo) {
    hideGate();
    pullNow();
  }

  S.pollTimer = setInterval(() => {
    if (document.visibilityState === 'visible' && S.cfg && !S.demo && !S.syncing
      && !S.items.some((i) => i.queued)) {
      pullNow();
    }
  }, 25000);

  if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
      navigator.serviceWorker.register('./sw.js').catch(() => {});
    });
  }
}

boot();
