import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { default: AskV2 } = await fixture(`export { default } from '@/v2/live/AskV2';`, {
  react: `export * from 'react';
    export const useState = (v) => globalThis.__hooks.state(v);
    export const useRef = (v) => globalThis.__hooks.ref(v);
    export const useEffect = (fn, deps) => globalThis.__hooks.effect(fn, deps);`,
  '@tanstack/react-query': `export const useQuery = (opts) => {
    const k = opts.queryKey?.[0];
    (globalThis.__queryCalls ??= []).push(opts);
    if (k === 'ask-cards') return { data: opts.enabled ? (globalThis.__cards ?? []) : undefined, isFetching: false, isPending: false, isError: false, isSuccess: !!opts.enabled, refetch: () => {} };
    if (k === 'ask-consult-requests') return { data: opts.enabled ? (globalThis.__consults ?? []) : undefined, isFetching: false, isPending: false, isError: false, isSuccess: !!opts.enabled, refetch: () => {} };
    if (k === 'ask-notes') return { data: opts.enabled ? (globalThis.__notes ?? []) : undefined, isFetching: false, isPending: false, isError: false, isSuccess: !!opts.enabled, refetch: () => {} };
    if (k === 'v2-card') {
      if (opts.enabled !== false) (globalThis.__cardFetches ??= []).push(opts.queryKey[1]);
      return { data: opts.enabled === false ? undefined : globalThis.__cardDetails?.[opts.queryKey[1]], isFetching: false, isLoading: false, isError: false, refetch: () => Promise.resolve() };
    }
    if (k === 'request') {
      if (opts.enabled !== false) (globalThis.__reqFetches ??= []).push(opts.queryKey[1]);
      return { data: opts.enabled === false ? undefined : globalThis.__reqDetails?.[opts.queryKey[1]], isFetching: false, isLoading: false, isError: false, refetch: () => Promise.resolve() };
    }
    if (k === 'cards' && opts.queryKey?.[3] === 'assignee') return { data: opts.enabled ? globalThis.__mine : undefined, isFetching: false, isError: false, refetch: () => Promise.resolve() };
    if (k === 'cards' && opts.queryKey?.[1] === 'detail') return { data: opts.enabled ? [] : undefined, isFetching: false, isError: false, refetch: () => Promise.resolve() };
    return { data: undefined, isFetching: false, isPending: false, isError: false, isSuccess: true, refetch: () => {} };
  };
  export const useQueryClient = () => ({ invalidateQueries: () => {} });`,
  '@/api/client': `export class ApiError extends Error {}; export const api = () => Promise.resolve({ items: [], total: 0 });`,
  '@/api/reviews': `export const useFollowups = (enabled) => ({ mixed: enabled === false ? [] : (globalThis.__asks ?? []), cardOf: (r) => globalThis.__of?.[r.id], loading: false, failed: false, refetch: () => {} });`,
  '@/api/staff': `export const useStaffAsk = () => ({ mutateAsync: async () => globalThis.__nextAsk });`,
  '@/app/session': `export const useSession = () => ({ user: { id: "t1", org_id: "o1", role: "teacher" }, role: "teacher" });`,
  '@/v2/live/ActionCards': `export const ActionCards = () => null;`,
  '@/v2/live/AskV2.css': '',
  '@/v2/live/Icons': `export const Chev = () => null; export const Send = () => null;`,
  '@/v2/live/OnState': `export const Facts = () => null;`,
  '@/v2/live/media': `export const useClassId = () => "c1"; export const useKids = () => ({ data: globalThis.__kids ?? [], isFetching: false, isError: false }); export const thisWeek = () => ({ today: "2026-12-30" }); export const EvidenceChips = () => null;`,
});

const nodes = (e) => (!e || typeof e !== 'object' ? [] : [e, ...[e.props?.children].flat(Infinity).flatMap(nodes)]);
const findAll = (e, pred) => nodes(e).filter(pred);
const textOf = (e) => (!e && e !== 0 ? '' : typeof e === 'string' || typeof e === 'number' ? String(e) : Array.isArray(e) ? e.map(textOf).join('') : typeof e === 'object' ? textOf(e.props?.children) : '');

/** 하위 함수형 컴포넌트까지 트리 단위로 상태를 보관하며 렌더 + effect 실행 */
function mountApp(Component, initialProps = {}) {
  const store = new Map();
  let pendingEffects = [];
  function renderNode(el, path) {
    if (!el || typeof el !== 'object') return el;
    if (Array.isArray(el)) return el.map((child, i) => renderNode(child, `${path}[${i}]`));
    if (typeof el.type === 'function') {
      const key = `${path}/${el.type.name || 'fn'}:${el.key ?? ''}`;
      let rec = store.get(key);
      if (!rec) { rec = { slots: [], deps: [] }; store.set(key, rec); }
      let idx = 0;
      const prev = globalThis.__hooks;
      globalThis.__hooks = {
        state(v) {
          const n = idx++;
          if (!(n in rec.slots)) rec.slots[n] = typeof v === 'function' ? v() : v;
          return [rec.slots[n], (x) => { rec.slots[n] = typeof x === 'function' ? x(rec.slots[n]) : x; }];
        },
        ref(v) {
          const n = idx++;
          return (rec.slots[n] ??= { current: v });
        },
        effect(fn, deps) {
          const n = idx++;
          const old = rec.deps[n];
          const changed = !deps || !old || deps.length !== old.length || deps.some((d, i) => !Object.is(d, old[i]));
          if (changed) {
            rec.deps[n] = deps ? [...deps] : undefined;
            pendingEffects.push(fn);
          }
        },
      };
      let out;
      try { out = el.type(el.props); } finally { globalThis.__hooks = prev; }
      return renderNode(out, key);
    }
    if (el.props && 'children' in el.props) {
      return { ...el, props: { ...el.props, children: renderNode(el.props.children, path) } };
    }
    return el;
  }
  return () => {
    let tree;
    for (let pass = 0; pass < 4; pass++) {
      pendingEffects = [];
      tree = renderNode({ type: Component, props: initialProps, key: null }, 'root');
      if (!pendingEffects.length) break;
      for (const fn of pendingEffects) fn();
    }
    return tree;
  };
}

const SLOT_PERIOD = { start: '2027-01-05T05:30:00Z', end: '2027-01-05T06:00:00Z' };

function makeStorage(initialTurns) {
  const map = new Map();
  if (initialTurns) map.set('yuchion.ask.v2.t1', JSON.stringify(initialTurns));
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => { map.set(k, v); },
    removeItem: (k) => { map.delete(k); },
    dump: (k) => map.get(k),
  };
}

test('[TEST] M136: 가온 상담을 확정한 뒤 새로고침해도 앞 말풍선이 채온 얘기로 바뀌지 않고 가온 줄은 확정된 현재 상태로 보여요', () => {
  const storage = makeStorage([{ id: 1, q: '가온이 상담 확정해 줘', tasks: ['consult'] }]);
  globalThis.window = {
    addEventListener: () => {},
    removeEventListener: () => {},
    matchMedia: () => ({ matches: true }),
    visualViewport: null,
  };
  globalThis.requestAnimationFrame = () => 1;
  globalThis.cancelAnimationFrame = () => {};
  globalThis.sessionStorage = storage;
  globalThis.__mine = 1;
  globalThis.__cards = [{ id: 'card-gaon', request_id: 'req-gaon', kind: 'consult_slots', child_name: '가온', request_type: 'consultation', title: '가온 상담' }];
  globalThis.__consults = [];
  globalThis.__asks = [{ id: 'rev-chaeon', child_name: '채온', request_preview: '채온 상담 부탁해요', target: { work_type: 'consultation' } }];
  globalThis.__of = { 'rev-chaeon': { id: 'card-chaeon', request_type: 'inquiry' } };
  globalThis.__cardDetails = {
    'card-gaon': {
      card: { version: 2, status: 'pending', kind: 'consult_slots', my_turn: true, assignee: { id: 't1', display_name: '담임', role: 'teacher' } },
      request: { id: 'req-gaon', status: 'awaiting_review' },
      parent_choices: [{ slot_id: 7, period: SLOT_PERIOD, room: '상담실' }],
      requested_mode: null,
      director_instruction: null,
    },
  };
  globalThis.__reqDetails = {};
  globalThis.__cardFetches = [];
  globalThis.__reqFetches = [];

  // 1) 처음 답을 받은 시점: 2건(가온·채온)이 보이고 sessionStorage에 스냅샷이 저장된다
  const render1 = mountApp(AskV2);
  const tree1 = render1();
  const text1 = textOf(tree1);
  assert.match(text1, /보호자 글 2건에 상담으로 확인할 일이 있어요/);
  assert.match(text1, /가온 상담/);
  assert.match(text1, /채온 보호자/);
  assert.match(text1, /이 시간으로 확정/);

  // 2) 가온 상담이 확정된 뒤 서버 목록에서는 가온 카드가 빠지고 채온만 남는다
  globalThis.__cards = [];
  globalThis.__cardDetails['card-gaon'] = {
    card: { version: 3, status: 'done', kind: 'consult_slots', my_turn: true, assignee: { id: 't1', display_name: '담임', role: 'teacher' } },
    request: { id: 'req-gaon', status: 'sent_or_booked' },
    parent_choices: [],
    requested_mode: null,
    director_instruction: null,
  };

  // 3) 화면을 새로고침(다시 마운트)해도 1번 턴 말풍선은 그때 한 말 그대로 남고, 가온 줄은 이미 확정된 현재 상태로 보인다
  const render2 = mountApp(AskV2);
  const tree2 = render2();
  const text2 = textOf(tree2);
  assert.match(text2, /보호자 글 2건에 상담으로 확인할 일이 있어요/, '앞 턴 말풍선이 채온 단독 문구로 바뀌면 안 돼요');
  assert.doesNotMatch(text2, /채온 보호자 글에 상담 부탁이 있어요/, '이전 턴이 다른 아이 얘기로 덮어써지면 안 돼요');
  assert.match(text2, /가온 상담/, '가온 상담 줄이 이전 턴에서 사라지면 안 돼요');
  assert.match(text2, /이미 확정된 상담이에요/, '가온 상담은 지금 확정된 상태로 보여야 해요');
  assert.doesNotMatch(text2, /이 시간으로 확정/, '이미 확정된 가온 상담에 확정 단추가 남아 있으면 안 돼요');
});

test('[TEST] M136: 저장된 이전 턴의 섞인 부탁·기다리는 중 줄도 완료된 현재 상태로 보여요(요청 ID로 카드 조회 안 함)', () => {
  const storage = makeStorage([{ id: 1, q: '상담 요청 확인해 줘', tasks: ['consult'] }]);
  globalThis.window = {
    addEventListener: () => {},
    removeEventListener: () => {},
    matchMedia: () => ({ matches: true }),
    visualViewport: null,
  };
  globalThis.requestAnimationFrame = () => 1;
  globalThis.cancelAnimationFrame = () => {};
  globalThis.sessionStorage = storage;
  globalThis.__cards = [];
  globalThis.__asks = [{ id: 'rev-chaeon', child_name: '채온', request_preview: '상담 요청해요', target: { work_type: 'consultation' } }];
  globalThis.__of = { 'rev-chaeon': { id: 'card-chaeon', request_type: 'inquiry' } };
  globalThis.__consults = [
    { id: 'req-daon', type: 'consultation', title: '다온 상담', status: 'needs_info', status_label: '학부모 응답 대기', child_name: '다온', waiting_state: 'choosing_slots' },
  ];
  globalThis.__cardDetails = {};
  globalThis.__reqDetails = {};
  globalThis.__cardFetches = [];
  globalThis.__reqFetches = [];

  const tree1 = mountApp(AskV2)();
  assert.match(textOf(tree1), /채온 보호자 글에 상담 부탁이 있어요/);
  assert.match(textOf(tree1), /다온 보호자가 시간을 고르는 중이에요/);

  // 이후 채온 부탁은 처리 완료되고(reviews에서 사라짐), 다온 상담은 확정됨
  globalThis.__asks = [];
  globalThis.__consults = [];
  globalThis.__reqDetails['req-daon'] = { request: { id: 'req-daon', type: 'consultation', status: 'sent_or_booked', status_label: '예약 확정' } };
  globalThis.__cardFetches = [];

  const tree2 = mountApp(AskV2)();
  const text2 = textOf(tree2);
  assert.match(text2, /채온 보호자 글에 상담 부탁이 있어요/, '그때 한 말은 그대로 남아야 해요');
  assert.match(text2, /처리를 마친 글이에요/, '끝난 섞인 부탁은 현재 완료 상태로 보여야 해요');
  assert.match(text2, /이미 확정된 상담이에요/, '확정된 기다리는 상담은 현재 상태로 보여야 해요');
  assert.ok(!globalThis.__cardFetches.includes('req-daon'), '기다리는 중 줄의 요청 ID로 카드 상세를 부르면 안 돼요');
});

test('[TEST] M136: 앞 턴이 고정된 상태에서 새 턴으로 상담을 다시 물으면 새 턴은 최신 목록을, 앞 턴은 그때 말을 지켜요', () => {
  const storage = makeStorage([{ id: 1, q: '가온이 상담 확정해 줘', tasks: ['consult'] }]);
  globalThis.window = {
    addEventListener: () => {},
    removeEventListener: () => {},
    matchMedia: () => ({ matches: true }),
    visualViewport: null,
  };
  globalThis.requestAnimationFrame = () => 1;
  globalThis.cancelAnimationFrame = () => {};
  globalThis.sessionStorage = storage;
  globalThis.__mine = 1;
  globalThis.__cards = [{ id: 'card-gaon', request_id: 'req-gaon', kind: 'consult_slots', child_name: '가온', request_type: 'consultation', title: '가온 상담' }];
  globalThis.__consults = [];
  globalThis.__asks = [{ id: 'rev-chaeon', child_name: '채온', request_preview: '채온 상담', target: { work_type: 'consultation' } }];
  globalThis.__of = { 'rev-chaeon': { id: 'card-chaeon', request_type: 'inquiry' } };
  globalThis.__cardDetails = {
    'card-gaon': {
      card: { version: 2, status: 'pending', kind: 'consult_slots', my_turn: true, assignee: { id: 't1', display_name: '담임', role: 'teacher' } },
      request: { id: 'req-gaon', status: 'awaiting_review' },
      parent_choices: [{ slot_id: 7, period: SLOT_PERIOD, room: '상담실' }],
      requested_mode: null,
      director_instruction: null,
    },
  };
  globalThis.__reqDetails = {};

  mountApp(AskV2)();
  const saved = JSON.parse(storage.dump('yuchion.ask.v2.t1'));
  assert.ok(Array.isArray(saved[0].snapshot) && saved[0].snapshot.length === 1, '1번 턴 스냅샷이 저장돼야 해요');

  // 가온 확정 후 2번 턴을 추가해 다시 마운트(2번 턴은 스냅샷 없음 → 최신 목록 조회)
  saved.push({ id: 2, q: '상담 요청 확인해 줘', tasks: ['consult'] });
  storage.setItem('yuchion.ask.v2.t1', JSON.stringify(saved));
  globalThis.__cards = [];
  globalThis.__cardDetails['card-gaon'] = {
    card: { version: 3, status: 'done', kind: 'consult_slots', my_turn: true, assignee: { id: 't1', display_name: '담임', role: 'teacher' } },
    request: { id: 'req-gaon', status: 'sent_or_booked' },
    parent_choices: [],
    requested_mode: null,
    director_instruction: null,
  };

  const tree = mountApp(AskV2)();
  const turnDivs = findAll(tree, (n) => n.props && 'data-turn' in n.props);
  assert.equal(turnDivs.length, 2);
  const t1Text = textOf(turnDivs[0]);
  const t2Text = textOf(turnDivs[1]);
  assert.match(t1Text, /보호자 글 2건에 상담으로 확인할 일이 있어요/, '1번 턴은 그때 말 그대로 남아야 해요');
  assert.match(t1Text, /이미 확정된 상담이에요/, '1번 턴 안의 가온 줄은 지금 확정 상태로 보여야 해요');
  assert.match(t2Text, /채온 보호자 글에 상담 부탁이 있어요/, '2번 턴은 지금 남은 채온만 보여야 해요');
  assert.doesNotMatch(t2Text, /가온 상담/, '2번 턴에는 이미 확정된 가온이 안 나와야 해요');
});

