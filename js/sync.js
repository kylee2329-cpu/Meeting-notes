/* ===========================================================
   sync.js — Firebase Realtime Database 동기화 (REST)
   · 구조: /meetingnotes/<syncId>/items/<id>.json   ← 회의록 한 건(암호문)
   · 내용(제목·원문·요약·결정·할 일)은 AES-256-GCM 암호문으로만 올라간다
   · 열쇠는 링크의 #k= 에만 있고 서버로 보내지 않는다
   · 항목마다 따로 PUT 해서, 다른 기기/AI 가 고친 다른 회의록을 덮지 않는다
   =========================================================== */

import { seal, unseal } from './crypto.js';

const RTDB = 'https://pickle-office-c7e87-default-rtdb.firebaseio.com';
const TIMEOUT = 15000;

export const base = (syncId) => `${RTDB}/meetingnotes/${encodeURIComponent(syncId)}`;

/** 배포 주소 + ?sync=…#k= 형태의 링크 */
export function linkFor(baseUrl, syncId, key) {
  const u = baseUrl.split('#')[0].split('?')[0];
  return `${u}?sync=${encodeURIComponent(syncId)}#k=${key}`;
}

async function req(url, opts = {}, timeout = TIMEOUT) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  try {
    const res = await fetch(url, { cache: 'no-store', ...opts, signal: ctrl.signal });
    if (!res.ok) {
      const err = new Error(`동기화 서버 오류 (${res.status})`);
      err.status = res.status;
      throw err;
    }
    const text = await res.text();
    return text ? JSON.parse(text) : null;
  } finally {
    clearTimeout(timer);
  }
}

const put = (body) => ({
  method: 'PUT',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

function keyError() {
  const e = new Error('열쇠가 맞지 않아요');
  e.code = 'key';
  return e;
}

/** 암호문에 넣을 본문 — 화면·AI 가 쓰는 내용 전부 */
export function bodyOf(it) {
  return {
    title: it.title || '',
    date: it.date || '',
    vendor: it.vendor || '',
    attendees: it.attendees || '',
    body: it.body || '',
    aiTitle: it.aiTitle || '',
    aiSummary: it.aiSummary || '',
    decisions: Array.isArray(it.decisions) ? it.decisions : [],
    todos: Array.isArray(it.todos) ? it.todos : [],
    photos: Array.isArray(it.photos) ? it.photos : [],
    notionUrl: it.notionUrl || '',
    reikaNote: it.reikaNote || '',
  };
}

/**
 * 서버의 회의록 전부를 복호화해 돌려준다.
 * · 없으면 빈 배열 · 열쇠가 틀리면 code:'key'
 */
export async function fetchItems(cfg) {
  const map = await req(`${base(cfg.syncId)}/items.json`);
  if (!map) return [];
  if (typeof map !== 'object') return [];
  const out = [];
  let unreadable = 0;
  for (const [id, box] of Object.entries(map)) {
    const meta = {
      id,
      status: ['pending', 'acked', 'done'].includes(box?.status) ? box.status : 'pending',
      createdAt: Number(box?.createdAt) || 0,
      updatedAt: Number(box?.updatedAt) || Number(box?.createdAt) || 0,
      deleted: !!box?.deleted,
    };
    const body = await unseal(cfg.key, box);
    if (!body) { unreadable += 1; continue; }
    out.push({ ...meta, ...body });
  }
  if (!out.length && unreadable) throw keyError();
  return out;
}

/** 한 건만 복호화해 돌려준다 (다른 기기·AI 가 먼저 고쳤는지 볼 때) */
export async function fetchItem(cfg, id) {
  const box = await req(`${base(cfg.syncId)}/items/${encodeURIComponent(id)}.json`);
  if (!box || typeof box !== 'object') return null;
  const body = await unseal(cfg.key, box);
  if (!body) return null;
  return {
    id,
    ...body,
    status: ['pending', 'acked', 'done'].includes(box.status) ? box.status : 'pending',
    createdAt: Number(box.createdAt) || 0,
    updatedAt: Number(box.updatedAt) || Number(box.createdAt) || 0,
    deleted: !!box.deleted,
  };
}

/** 한 건만 봉인해 items/<id> 에 올린다 — 다른 항목은 건드리지 않는다 */
export async function pushItem(cfg, item) {
  const box = await seal(cfg.key, bodyOf(item));
  await req(`${base(cfg.syncId)}/items/${encodeURIComponent(item.id)}.json`, put({
    ...box,
    status: item.status,
    createdAt: item.createdAt,
    updatedAt: item.updatedAt,
    deleted: !!item.deleted,
  }));
  return true;
}

/** 테스트·정리용: 보관함을 통째로 지운다 */
export async function wipeItems(cfg) {
  await req(`${base(cfg.syncId)}.json`, { method: 'DELETE' });
  return true;
}
