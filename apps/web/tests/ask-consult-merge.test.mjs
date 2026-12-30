import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { fixture } from './render.mjs';

const { default: AskV2 } = await fixture(`export { default } from '@/v2/live/AskV2';`, {
  react: `export * from 'react';
    export const useState = (v) => globalThis.__useState ? globalThis.__useState(v) : [typeof v === 'function' ? v() : v, () => {}];
    export const useRef = (v) => globalThis.__useRef ? globalThis.__useRef(v) : { current: v };
    export const useEffect = () => {};`,
  '@tanstack/react-query': `export const useQuery = (opts) => {
    const k = opts.queryKey?.[0];
    (globalThis.__queryOpts ??= new Map()).set(k, opts);
    if (k === 'ask-cards') return { data: opts.enabled ? (globalThis.__cards ?? []) : undefined, isFetching: false, isError: false, isSuccess: true, refetch: () => {} };
    if (k === 'ask-consult-requests') return { data: opts.enabled ? (globalThis.__consults ?? []) : undefined, isFetching: false, isError: false, isSuccess: true, refetch: () => {} };
    if (k === 'v2-card') {
      (globalThis.__cardFetches ??= []).push(opts.queryKey[1]);
      return { data: globalThis.__details?.[opts.queryKey[1]], isFetching: false, isLoading: false, isError: false, refetch: () => Promise.resolve() };
    }
    if (k === 'cards' && opts.queryKey?.[3] === 'assignee') return { data: opts.enabled ? globalThis.__mine : undefined, isFetching: false, isError: false, refetch: () => Promise.resolve() };
    if (k === 'cards' && opts.queryKey?.[1] === 'detail') return { data: opts.enabled ? (globalThis.__reviews ?? []) : undefined, isFetching: false, isError: false, refetch: () => Promise.resolve() };
    return { data: undefined, isFetching: false, isError: false, isSuccess: true, refetch: () => {} };
  };
  export const useQueryClient = () => ({ invalidateQueries: (q) => { (globalThis.__invalidated ??= []).push(q?.queryKey); } });`,
  '@/api/client': `export class ApiError extends Error {}; export const api = (url, init) => {
    (globalThis.__apiCalls ??= []).push([url, init]);
    return globalThis.__apiImpl ? globalThis.__apiImpl(url, init) : Promise.resolve({ items: [], total: 0 });
  };`,
  '@/api/reviews': `export const useFollowups = () => ({ mixed: [], cardOf: () => undefined, loading: false, failed: false, refetch: () => {} });`,
  '@/api/staff': `export const useStaffAsk = () => ({});`,
  '@/app/session': `export const useSession = () => ({ user: { id: "t1", org_id: "o1", role: "teacher" }, role: "teacher" });`,
  '@/v2/live/ActionCards': `export const ActionCards = () => null;`,
  '@/v2/live/AskV2.css': '',
  '@/v2/live/Icons': `export const Chev = () => null; export const Send = () => null;`,
  '@/v2/live/OnState': `export const Facts = () => null;`,
  '@/v2/live/media': `export const useClassId = () => "c1"; export const useKids = () => ({}); export const thisWeek = () => ({ today: "2026-12-30" }); export const EvidenceChips = () => null;`,
});

const nodes = (e) => (!e || typeof e !== 'object' ? [] : [e, ...[e.props?.children].flat(Infinity).flatMap(nodes)]);
const find = (e, pred) => nodes(e).find(pred);
const textOf = (e) => (!e && e !== 0 ? '' : typeof e === 'string' || typeof e === 'number' ? String(e) : Array.isArray(e) ? e.map(textOf).join('') : typeof e === 'object' ? textOf(e.props?.children) : '');

function runner(Component, props = {}) {
  const slots = [];
  let idx;
  return () => {
    idx = 0;
    globalThis.__useState = (v) => {
      const n = idx++;
      if (!(n in slots)) slots[n] = typeof v === 'function' ? v() : v;
      return [slots[n], (x) => { slots[n] = typeof x === 'function' ? x(slots[n]) : x; }];
    };
    globalThis.__useRef = (v) => {
      const n = idx++;
      return (slots[n] ??= { current: v });
    };
    try { return Component(props); } finally { globalThis.__useState = undefined; globalThis.__useRef = undefined; }
  };
}

const SLOT_PERIOD = { start: '2026-12-31T01:00:00Z', end: '2026-12-31T01:30:00Z' };
const slotDetail = (cardId, requestId) => ({
  card: { version: 2, status: 'pending', kind: 'consult_slots', my_turn: true, assignee: { id: 't1', display_name: '담임', role: 'teacher' } },
  request: { id: requestId, status: 'awaiting_review' },
  parent_choices: [{ slot_id: 7, period: SLOT_PERIOD, room: '상담실' }],
  requested_mode: null,
  director_instruction: null,
});

function setup({ cards = [], consults = [], details = {}, mine = 1, reviews = [], apiImpl } = {}) {
  globalThis.window = globalThis;
  globalThis.sessionStorage = {
    getItem: (k) => (k.endsWith('.at') ? null : JSON.stringify([{ id: 1, q: '상담 요청 확인해 줘', tasks: ['consult'] }])),
  };
  globalThis.__cards = cards;
  globalThis.__consults = consults;
  globalThis.__details = details;
  globalThis.__mine = mine;
  globalThis.__reviews = reviews;
  globalThis.__cardFetches = [];
  globalThis.__apiCalls = [];
  globalThis.__invalidated = [];
  globalThis.__queryOpts = new Map();
  globalThis.__apiImpl = apiImpl;
}

const renderHtml = () => renderToStaticMarkup(createElement(MemoryRouter, null, createElement(AskV2)));

test('[TEST] 지금 확정할 상담에만 확정 단추가 나오고 기다리는 중 줄에는 확정 단추나 카드 상세 조회가 붙지 않아요', () => {
  setup({
    cards: [{ id: 'card-todo', request_id: 'req-todo', kind: 'consult_slots', child_name: '하늘', request_type: 'consultation', title: '하늘 상담' }],
    consults: [
      { id: 'req-wait', type: 'consultation', title: '가온 상담', status: 'needs_info', status_label: '학부모 응답 대기', child_name: '가온', waiting_state: 'choosing_slots' },
    ],
    details: { 'card-todo': slotDetail('card-todo', 'req-todo') },
  });
  const html = renderHtml();
  const todoSection = html.match(/<section[^>]*aria-label="상담"[\s\S]*?<\/section>/)?.[0] ?? '';
  const waitSection = html.match(/<section[^>]*aria-label="기다리는 중인 상담"[\s\S]*?<\/section>/)?.[0] ?? '';
  assert.ok(todoSection, '지금 확인할 상담 카드가 있어야 해요');
  assert.ok(waitSection, '기다리는 중인 상담 카드가 있어야 해요');
  assert.match(todoSection, /이 시간으로 확정/, '할 일 상담 카드에는 확정 단추가 보여야 해요');
  assert.doesNotMatch(waitSection, /이 시간으로 확정|불러오지 못했어요|보호자가 고른 시간을 불러오고 있어요/, '기다리는 중 줄에는 확정 단추가 없어야 해요');
  assert.match(waitSection, /href="\/teacher\/consults\/req-wait".*가온 상담.*보호자가 시간을 고르는 중/);
  assert.deepEqual(globalThis.__cardFetches, ['card-todo'], '요청 ID(req-wait)로 카드 상세를 조회하면 안 돼요');
  for (const key of ['ask-cards', 'ask-consult-requests']) {
    const opts = globalThis.__queryOpts.get(key);
    assert.equal(opts.refetchOnWindowFocus, false, `${key} refetchOnWindowFocus`);
    assert.equal(opts.refetchOnReconnect, false, `${key} refetchOnReconnect`);
  }
});

test('[TEST] 판단 필요(uncertain) 상담도 보호자가 시간을 고르면 확정 단추가 나오고 바로 확정돼요', async () => {
  const uncCard = { id: 'card-unc', request_id: 'req-unc', kind: 'consult_slots', child_name: '가온', request_type: 'consultation', title: '판단 필요 상담' };
  const repCard = { id: 'card-unc-rep', request_id: 'req-unc', kind: 'director_report', child_name: '가온', request_type: 'consultation', title: '원장 보고' };
  setup({
    cards: [],
    consults: [],
    details: { 'card-unc': slotDetail('card-unc', 'req-unc') },
    apiImpl: async (url) => {
      if (url.includes('filter=needs_review')) return { items: [], total: 0 };
      if (url.includes('filter=uncertain')) return { items: [uncCard, repCard], total: 2 };
      if (url === '/api/v1/cards/card-unc/bookings') return { booking: { id: 'b-unc' } };
      return { items: [], total: 0 };
    },
  });

  // loadAskCards가 uncertain 버킷의 consult_slots를 읽어 온다
  renderHtml();
  const loaded = await globalThis.__queryOpts.get('ask-cards').queryFn();
  assert.ok(loaded.some((c) => c.id === 'card-unc'));

  // 보호자가 시간을 고른 뒤(awaiting_review): ConsultRow에 확정 단추가 뜨고 클릭하면 확정된다
  globalThis.__cards = loaded;
  globalThis.__consults = [];
  const root = AskV2();
  const taskEl = find(root, (n) => Array.isArray(n.props?.tasks) && n.props.tasks.includes('consult'));
  const taskTree = taskEl.type(taskEl.props);
  const choiceEl = find(taskTree, (n) => typeof n.type === 'function' && n.props?.row?.id === 'card-unc');
  assert.ok(choiceEl, '판단 필요 상담(consult_slots)도 ConsultRow로 그려져야 해요');
  assert.equal(find(taskTree, (n) => n.props?.row?.id === 'card-unc-rep' || n.props?.to === '/teacher/inbox/card-unc-rep'), undefined, '원장 보고 카드는 빠야 해요');

  const r = runner(choiceEl.type, choiceEl.props);
  const before = r();
  const btn = find(before, (n) => n.type === 'button' && textOf(n) === '이 시간으로 확정');
  assert.ok(btn, '판단 필요 상담에도 이 시간으로 확정 단추가 보여야 해요');
  btn.props.onClick();
  for (let i = 0; i < 8; i++) await Promise.resolve();
  assert.equal(globalThis.__apiCalls.filter(([u]) => u === '/api/v1/cards/card-unc/bookings').length, 1);
  assert.match(textOf(r()), /상담 시간을 확정했어요/);
});
