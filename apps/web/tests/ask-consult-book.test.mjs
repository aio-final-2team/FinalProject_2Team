import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { fixture } from './render.mjs';

const mocks = {
  react: `export * from 'react';
    export const useState = (v) => globalThis.__useState ? globalThis.__useState(v) : [typeof v === 'function' ? v() : v, () => {}];
    export const useRef = (v) => globalThis.__useRef ? globalThis.__useRef(v) : { current: v };
    export const useEffect = () => {};`,
  '@tanstack/react-query': `export const useQuery = (opts) => {
    const k = opts.queryKey?.[0];
    if (k === 'ask-cards') { globalThis.__askCardsOpts = opts; return { data: opts.enabled ? (globalThis.__cards ?? []) : undefined, isFetching: false, isError: false, isSuccess: true, refetch: () => {} }; }
    if (k === 'v2-card') return { data: globalThis.__detail, isFetching: false, isLoading: false, isError: !!globalThis.__detailError, refetch: globalThis.__refetchDetail ?? (() => Promise.resolve()) };
    if (k === 'cards' && opts.queryKey?.[3] === 'assignee') return { data: opts.enabled ? globalThis.__mine : undefined, isFetching: false, isError: false, refetch: globalThis.__refetchMine ?? (() => Promise.resolve()) };
    if (k === 'cards' && opts.queryKey?.[1] === 'detail') return { data: opts.enabled ? (globalThis.__reviews ?? []) : undefined, isFetching: false, isError: false, refetch: globalThis.__refetchReviews ?? (() => Promise.resolve()) };
    return { data: undefined, isFetching: false, isError: false, isSuccess: true, refetch: () => {} };
  };
  export const useQueryClient = () => ({ invalidateQueries: (q) => { (globalThis.__invalidated ??= []).push(q?.queryKey); } });`,
  '@/api/client': `export class ApiError extends Error {
    constructor(status, message, code, details) { super(message); this.status = status; this.code = code; this.details = details; }
  };
  export const api = (url, init) => {
    (globalThis.__apiCalls ??= []).push([url, init]);
    return globalThis.__apiImpl ? globalThis.__apiImpl(url, init) : new Promise(() => {});
  };`,
  '@/api/reviews': `export const useFollowups = () => ({ mixed: [], cardOf: () => undefined, loading: false, failed: false, refetch: () => {} });`,
  '@/api/staff': `export const useStaffAsk = () => ({});`,
  '@/app/session': `export const useSession = () => ({ user: globalThis.__user ?? { id: "t1", org_id: "o1", role: "teacher" }, role: (globalThis.__user?.role ?? "teacher") });`,
  '@/v2/live/ActionCards': `export const ActionCards = () => null;`,
  '@/v2/live/AskV2.css': '',
  '@/v2/live/Icons': `export const Chev = () => null; export const Send = () => null;`,
  '@/v2/live/OnState': `export const Facts = () => null;`,
  '@/v2/live/media': `export const useClassId = () => "c1"; export const useKids = () => ({}); export const thisWeek = () => ({ today: "2026-12-30" }); export const EvidenceChips = () => null;`,
};

const { default: AskV2 } = await fixture(`export { default } from '@/v2/live/AskV2';`, mocks);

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
    try {
      return Component(props);
    } finally {
      globalThis.__useState = undefined;
      globalThis.__useRef = undefined;
    }
  };
}

const SLOT_PERIOD = { start: '2026-12-31T01:00:00Z', end: '2026-12-31T01:30:00Z' }; // KST 12/31 10:00~10:30
const baseDetail = (overrides = {}) => ({
  card: { version: 2, status: 'pending', kind: 'consult_slots', my_turn: true, assignee: { id: 't1', display_name: '담임', role: 'teacher' }, ...(overrides.card ?? {}) },
  request: { id: 'req-1', status: 'awaiting_review', ...(overrides.request ?? {}) },
  parent_choices: overrides.parent_choices ?? [{ slot_id: 7, period: SLOT_PERIOD, room: '상담실' }],
  requested_mode: overrides.requested_mode ?? null,
  director_instruction: overrides.director_instruction ?? null,
});

function setupConsult({ detail, mine = 1, reviews = [], apiImpl, refetchDetail } = {}) {
  globalThis.window = globalThis;
  globalThis.sessionStorage = { getItem: (k) => (k.endsWith('.at') ? null : JSON.stringify([{ id: 1, q: '상담 요청 확인해 줘', tasks: ['consult'] }])) };
  globalThis.__user = undefined;
  globalThis.__cards = [{ id: 'c0', kind: 'consult_slots', child_name: '하늘', title: '친구 관계 상담' }];
  globalThis.__detail = detail;
  globalThis.__askCardsOpts = undefined;
  globalThis.__detailError = false;
  globalThis.__mine = mine;
  globalThis.__reviews = reviews;
  globalThis.__apiCalls = [];
  globalThis.__invalidated = [];
  globalThis.__apiImpl = apiImpl;
  globalThis.__refetchDetail = refetchDetail ?? (() => Promise.resolve());
  globalThis.__refetchMine = () => Promise.resolve();
  globalThis.__refetchReviews = () => Promise.resolve();
}

function getChoiceElement() {
  const root = AskV2();
  const taskEl = find(root, (n) => Array.isArray(n.props?.tasks) && n.props.tasks.includes('consult'));
  assert.ok(taskEl, 'TaskReply가 있어야 해요');
  const taskTree = taskEl.type(taskEl.props);
  const choiceEl = find(taskTree, (n) => typeof n.type === 'function' && n.props?.row?.id === 'c0' && n.props?.row?.to === '/teacher/inbox/c0');
  assert.ok(choiceEl, '상담 카드 안에 ConsultRow가 있어야 해요');
  return choiceEl;
}

const renderHtml = () => renderToStaticMarkup(createElement(MemoryRouter, null, createElement(AskV2)));
const flush = async () => { for (let i = 0; i < 8; i++) await Promise.resolve(); };

test('[TEST] 담당 상담은 시간 선택과 확정 단추를 보이고 눌러야만 bookings API를 호출해요', async () => {
  setupConsult({
    detail: baseDetail(),
    apiImpl: async () => ({ booking: { id: 'b1' } }),
  });
  const choiceEl = getChoiceElement();
  const r = runner(choiceEl.type, choiceEl.props);
  const tree = r();
  const txt = textOf(tree);
  assert.match(txt, /12월 31일/);
  assert.match(txt, /10:00 ~ 10:30/);
  assert.match(txt, /이 시간으로 확정/);
  assert.equal(globalThis.__apiCalls.length, 0, '누르기 전에는 예약 API를 부르지 않아요');

  find(tree, (n) => n.type === 'button' && textOf(n) === '이 시간으로 확정').props.onClick();
  await flush();
  const bookCalls = globalThis.__apiCalls.filter(([u]) => u === '/api/v1/cards/c0/bookings');
  assert.equal(bookCalls.length, 1);
  assert.deepEqual(JSON.parse(bookCalls[0][1].body), { version: 2, slot_id: 7 });

  const after = r();
  const afterTxt = textOf(after);
  assert.match(afterTxt, /상담 시간을 확정했어요/);
  assert.doesNotMatch(afterTxt, /보호자가 고른 시간을 확정해 주세요/, '확정 뒤에는 요청 문구가 사라져야 해요');
  const link = find(after, (n) => n.props?.to === '/teacher/consults/req-1' && textOf(n) === '상담 보기');
  assert.ok(link, '확정 후 상담 보기 링크는 /teacher/consults/{requestId}여야 해요');
  assert.match(link.props.className ?? '', /\bbtn\b/, '상담 보기는 누르는 단추 모양이어야 해요');
  assert.ok(!globalThis.__invalidated.some((k) => k?.[0] === 'ask-cards'), '완료 안내가 사라지지 않게 ask-cards를 즉시 무효화하지 않아요');
});

test('[TEST] 이 시간으로 확정을 연달아 두 번 눌러도 bookings API는 한 번만 호출해요', async () => {
  let resolveBook;
  setupConsult({
    detail: baseDetail(),
    apiImpl: () => new Promise((res) => { resolveBook = res; }),
  });
  const choiceEl = getChoiceElement();
  const r = runner(choiceEl.type, choiceEl.props);
  const btn = find(r(), (n) => n.type === 'button' && textOf(n) === '이 시간으로 확정');
  btn.props.onClick();
  btn.props.onClick();
  assert.equal(globalThis.__apiCalls.filter(([u]) => u === '/api/v1/cards/c0/bookings').length, 1);
  resolveBook({ booking: { id: 'b1' } });
  await flush();
});

test('[TEST] 409 ALREADY_DECIDED 뒤 재조회해 후보가 비어도 오류가 남고 확정 완료로 보여요', async () => {
  setupConsult({
    detail: baseDetail(),
    apiImpl: async () => { const e = new Error('이미 결정한 카드예요.'); e.status = 409; e.code = 'ALREADY_DECIDED'; throw e; },
    refetchDetail: async () => {
      globalThis.__detail = baseDetail({ card: { status: 'done', version: 3 }, request: { id: 'req-1', status: 'sent_or_booked' }, parent_choices: [] });
    },
  });
  const choiceEl = getChoiceElement();
  const r = runner(choiceEl.type, choiceEl.props);
  find(r(), (n) => n.type === 'button' && textOf(n) === '이 시간으로 확정').props.onClick();
  await flush();
  const afterTxt = textOf(r());
  assert.match(afterTxt, /다른 분이 먼저 정했어요\./);
  assert.doesNotMatch(afterTxt, /이미 결정한 카드예요\./);
  assert.match(afterTxt, /이미 확정된 상담이에요/);
  assert.match(afterTxt, /이미 상담 시간이 확정된 글이에요/);
  assert.doesNotMatch(afterTxt, /보호자가 고른 시간을 확정해 주세요/);
  assert.doesNotMatch(afterTxt, /아직 보호자가 고른 시간이 없어요/);
});

test('[TEST] 409 SLOT_TAKEN 뒤 재조회해 후보가 비어도 오류가 남고 재제안 안내로 보여요', async () => {
  setupConsult({
    detail: baseDetail(),
    apiImpl: async () => { const e = new Error('그 시간은 다른 상담이 확정됐거나 다른 보호자가 고르고 있어요.'); e.status = 409; e.code = 'SLOT_TAKEN'; throw e; },
    refetchDetail: async () => {
      globalThis.__detail = baseDetail({ card: { status: 'pending', version: 3 }, request: { id: 'req-1', status: 'needs_info' }, parent_choices: [] });
    },
  });
  const choiceEl = getChoiceElement();
  const r = runner(choiceEl.type, choiceEl.props);
  find(r(), (n) => n.type === 'button' && textOf(n) === '이 시간으로 확정').props.onClick();
  await flush();
  const afterTxt = textOf(r());
  assert.match(afterTxt, /그 시간은 다른 상담이 확정됐거나/);
  assert.match(afterTxt, /다른 상담 시간을 다시 제안했어요/);
  assert.doesNotMatch(afterTxt, /아직 보호자가 고른 시간이 없어요/);
});

test('[TEST] 403 FORBIDDEN_ROLE 뒤에도 카드를 재조회해 오류와 현재 상태를 보여 줘요', async () => {
  let refetched = false;
  setupConsult({
    detail: baseDetail(),
    apiImpl: async () => { const e = new Error('이 일을 할 권한이 없어요.'); e.status = 403; e.code = 'FORBIDDEN_ROLE'; throw e; },
    refetchDetail: async () => {
      refetched = true;
      globalThis.__detail = baseDetail({ card: { my_turn: false, assignee: { id: 't2', display_name: '다른 선생님', role: 'teacher' } } });
      globalThis.__mine = null;
    },
  });
  const choiceEl = getChoiceElement();
  const r = runner(choiceEl.type, choiceEl.props);
  find(r(), (n) => n.type === 'button' && textOf(n) === '이 시간으로 확정').props.onClick();
  await flush();
  assert.equal(refetched, true);
  const afterTxt = textOf(r());
  assert.match(afterTxt, /이 일을 할 권한이 없어요\./);
  assert.match(afterTxt, /담당 선생님만/);
  assert.doesNotMatch(afterTxt, /이 시간으로 확정/);
});

test('[TEST] 담당이 아니거나 선행 검토, 보류, 원장 보고 상태면 확정 단추를 막아요', () => {
  const cases = [
    ['담당 아님(my_turn false)', { detail: baseDetail({ card: { my_turn: false } }), mine: 1 }, /담당 선생님만/],
    ['담당 아님(mine null)', { detail: baseDetail(), mine: null }, /담당 선생님만/],
    ['원장 담당', { detail: baseDetail({ card: { assignee: { id: 'd1', display_name: '원장님', role: 'director' } } }), mine: 1 }, /담당 선생님만/],
    ['선행 검토 있음', { detail: baseDetail(), mine: 1, reviews: [{ target: { card_id: 'c0' } }] }, /먼저 확인할 일이 있어요|확정하기 전에 확인할 일이 있어요/],
    ['보류 중', { detail: baseDetail({ card: { status: 'on_hold' } }), mine: 1 }, /보류/],
    ['원장 지시 대기', { detail: baseDetail({ request: { id: 'req-1', status: 'escalated' } }), mine: 1 }, /원장님 지시/],
  ];
  for (const [label, opts, re] of cases) {
    setupConsult(opts);
    const html = renderHtml();
    assert.doesNotMatch(html, /이 시간으로 확정/, `${label}: 확정 단추가 숨겨져야 해요`);
    assert.match(html, re, `${label}: 막힌 까닭 안내가 보여야 해요`);
  }
});

test('[TEST] 보호자가 아직 시간을 안 골랐고 오류가 없으면 미선택 안내만 보여요', () => {
  setupConsult({ detail: baseDetail({ parent_choices: [] }) });
  const html = renderHtml();
  assert.match(html, /아직 보호자가 고른 시간이 없어요/);
  assert.doesNotMatch(html, /이 시간으로 확정/);
});

test('[TEST] 원장님 지시가 있으면 대화 카드 안에서 함께 보여 줘요', () => {
  setupConsult({ detail: baseDetail({ director_instruction: { text: '면담 전 학부모 안내문 확인 부탁드려요.' } }) });
  const html = renderHtml();
  assert.match(html, /원장님 지시/);
  assert.match(html, /면담 전 학부모 안내문 확인 부탁드려요\./);
});

test('[TEST] B: ask-cards는 창 포커스나 재연결 시 자동 재조회하지 않아요', () => {
  setupConsult({ detail: baseDetail() });
  const root = AskV2();
  const taskEl = find(root, (n) => Array.isArray(n.props?.tasks) && n.props.tasks.includes('consult'));
  assert.ok(taskEl);
  taskEl.type(taskEl.props);
  assert.equal(globalThis.__askCardsOpts?.refetchOnWindowFocus, false);
  assert.equal(globalThis.__askCardsOpts?.refetchOnReconnect, false);
});

test('[TEST] G: 상담 목록 줄은 wrapper div 없이 바로 그려 구분선이 살아 있어요', () => {
  setupConsult({ detail: baseDetail() });
  globalThis.__cards = [
    { id: 'c0', kind: 'consult_slots', child_name: '하늘', title: '상담 1' },
    { id: 'c1', kind: 'consult_summary', child_name: '노을', title: '상담 2' },
  ];
  const html = renderHtml();
  assert.match(html, /class="list"><a class="li"/);
  assert.doesNotMatch(html, /class="list"><div><a class="li"/);
});

test('[TEST] H: 원장님에게는 담당 선생님만 확정할 수 있다는 까닭을 보여 줘요', () => {
  setupConsult({ detail: baseDetail(), mine: undefined });
  globalThis.__user = { id: 'd1', org_id: 'o1', role: 'director' };
  const html = renderHtml();
  assert.doesNotMatch(html, /이 시간으로 확정/);
  assert.match(html, /담당 선생님만 시간을 확정할 수 있어요/);
  assert.doesNotMatch(html, /현재 상태를 확인한 뒤/);
});
