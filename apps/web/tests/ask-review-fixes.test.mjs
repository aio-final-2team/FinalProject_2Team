import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const nodes = (e) => (!e || typeof e !== 'object' ? [] : [e, ...[e.props?.children].flat(Infinity).flatMap(nodes)]);
const find = (e, pred) => nodes(e).find(pred);
const findAll = (e, pred) => nodes(e).filter(pred);
const textOf = (e) => (!e && e !== 0 ? '' : typeof e === 'string' || typeof e === 'number' ? String(e) : Array.isArray(e) ? e.map(textOf).join('') : typeof e === 'object' ? textOf(e.props?.children) : '');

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
  return (nextProps = initialProps) => {
    let tree;
    for (let pass = 0; pass < 4; pass++) {
      pendingEffects = [];
      tree = renderNode({ type: Component, props: nextProps, key: null }, 'root');
      if (!pendingEffects.length) break;
      for (const fn of pendingEffects) fn();
    }
    return tree;
  };
}

function makeStorage(entries = {}) {
  const map = new Map(Object.entries(entries));
  return new Proxy({
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => { map.set(k, String(v)); },
    removeItem: (k) => { map.delete(k); },
    clear: () => map.clear(),
    key: (i) => [...map.keys()][i] ?? null,
    get length() { return map.size; },
    _map: map,
  }, {
    ownKeys: () => [...map.keys()],
    getOwnPropertyDescriptor: (t, p) => (map.has(p) ? { enumerable: true, configurable: true, value: map.get(p) } : Object.getOwnPropertyDescriptor(t, p)),
  });
}

const { default: AskV2, answerTurn } = await fixture(`export { default, answerTurn } from '@/v2/live/AskV2';`, {
  react: `export * from 'react';
    export const useState = (v) => globalThis.__hooks.state(v);
    export const useRef = (v) => globalThis.__hooks.ref(v);
    export const useEffect = (fn, deps) => globalThis.__hooks.effect(fn, deps);`,
  '@tanstack/react-query': `export const useQuery = (opts) => {
    const k = opts.queryKey?.[0];
    if (k === 'ask-cards') return { data: opts.enabled ? (globalThis.__cards ?? []) : undefined, isFetching: false, isPending: false, isError: false, isSuccess: !!opts.enabled, refetch: () => Promise.resolve() };
    if (k === 'ask-consult-requests') return { data: opts.enabled ? (globalThis.__consults ?? []) : undefined, isFetching: false, isPending: false, isError: false, isSuccess: !!opts.enabled, refetch: () => Promise.resolve() };
    if (k === 'ask-notes') return { data: opts.enabled ? (globalThis.__notes ?? []) : undefined, isFetching: false, isPending: false, isError: false, isSuccess: !!opts.enabled, refetch: () => Promise.resolve() };
    if (k === 'ask-cal') return { data: opts.enabled ? (globalThis.__cal ?? []) : undefined, isFetching: false, isPending: false, isError: false, isSuccess: !!opts.enabled, refetch: () => Promise.resolve() };
    if (k === 'v2-card') {
      if (opts.enabled !== false) (globalThis.__cardFetches ??= []).push(opts.queryKey[1]);
      return { data: opts.enabled === false ? undefined : globalThis.__cardDetails?.[opts.queryKey[1]], isFetching: false, isLoading: false, isError: false, refetch: globalThis.__refetchCard ?? (() => Promise.resolve()) };
    }
    if (k === 'request') {
      if (opts.enabled !== false) (globalThis.__reqFetches ??= []).push(opts.queryKey[1]);
      return { data: opts.enabled === false ? undefined : globalThis.__reqDetails?.[opts.queryKey[1]], isFetching: false, isLoading: false, isError: false, refetch: () => Promise.resolve() };
    }
    if (k === 'cards' && opts.queryKey?.[3] === 'assignee') {
      return {
        data: opts.enabled ? globalThis.__mine : undefined,
        isFetching: !!globalThis.__mineFetching,
        isError: !!globalThis.__mineError,
        refetch: () => { globalThis.__mineRetried = (globalThis.__mineRetried ?? 0) + 1; return Promise.resolve(); },
      };
    }
    if (k === 'cards' && opts.queryKey?.[1] === 'detail') {
      return {
        data: opts.enabled ? (globalThis.__reviews ?? []) : undefined,
        isFetching: !!globalThis.__reviewsFetching,
        isError: !!globalThis.__reviewsError,
        refetch: () => { globalThis.__reviewsRetried = (globalThis.__reviewsRetried ?? 0) + 1; return Promise.resolve(); },
      };
    }
    return { data: undefined, isFetching: false, isPending: false, isError: false, isSuccess: true, refetch: () => Promise.resolve() };
  };
  export const useQueryClient = () => ({
    invalidateQueries: (q) => { (globalThis.__invalidated ??= []).push(q?.queryKey); },
  });`,
  '@/api/client': `export class ApiError extends Error {
    constructor(status, message, code, details) { super(message); this.status = status; this.code = code; this.details = details; }
  };
  export const api = (url, init) => globalThis.__apiImpl ? globalThis.__apiImpl(url, init) : Promise.resolve({ items: [], total: 0 });`,
  '@/api/reviews': `export const useFollowups = (enabled) => ({ mixed: enabled === false ? [] : (globalThis.__asks ?? []), cardOf: (r) => globalThis.__of?.[r.id], loading: false, failed: false, refetch: () => {} });`,
  '@/api/staff': `export const useStaffAsk = () => ({ mutateAsync: async () => globalThis.__nextAsk });`,
  '@/app/session': `export const useSession = () => ({ user: globalThis.__sessionUser, role: globalThis.__sessionUser?.role ?? null });`,
  '@/v2/live/ActionCards': `export const ActionCards = () => null;`,
  '@/v2/live/AskV2.css': '',
  '@/v2/live/Icons': `export const Chev = () => null; export const Send = () => null;`,
  '@/v2/live/OnState': `export const Facts = ({ rows }) => ({ type: 'div', props: { children: rows.map(([k, v]) => k + ':' + v).join('|') } });`,
  '@/v2/live/media': `export const useClassId = () => "c1"; export const useKids = () => ({ data: globalThis.__kids ?? [], isFetching: false, isError: false, refetch: () => Promise.resolve() }); export const thisWeek = () => ({ today: globalThis.__today ?? "2026-12-30" }); export const EvidenceChips = () => null;`,
});

function resetAsk(overrides = {}) {
  globalThis.window = {
    addEventListener: () => {},
    removeEventListener: () => {},
    matchMedia: () => ({ matches: true }),
    visualViewport: null,
  };
  globalThis.requestAnimationFrame = () => 1;
  globalThis.cancelAnimationFrame = () => {};
  globalThis.__today = overrides.today ?? '2026-12-30';
  globalThis.__sessionUser = overrides.user ?? { id: 't1', org_id: 'o1', role: 'teacher', classroom_ids: ['c1'] };
  globalThis.sessionStorage = makeStorage(overrides.storage ?? {});
  globalThis.__cards = overrides.cards ?? [];
  globalThis.__consults = overrides.consults ?? [];
  globalThis.__notes = overrides.notes ?? [];
  globalThis.__cal = overrides.cal ?? [];
  globalThis.__kids = overrides.kids ?? [];
  globalThis.__asks = overrides.asks ?? [];
  globalThis.__of = overrides.of ?? {};
  globalThis.__cardDetails = overrides.cardDetails ?? {};
  globalThis.__reqDetails = overrides.reqDetails ?? {};
  globalThis.__mine = overrides.mine ?? 1;
  globalThis.__mineFetching = !!overrides.mineFetching;
  globalThis.__mineError = !!overrides.mineError;
  globalThis.__reviews = overrides.reviews ?? [];
  globalThis.__reviewsFetching = !!overrides.reviewsFetching;
  globalThis.__reviewsError = !!overrides.reviewsError;
  globalThis.__mineRetried = 0;
  globalThis.__reviewsRetried = 0;
  globalThis.__cardFetches = [];
  globalThis.__reqFetches = [];
  globalThis.__invalidated = [];
  globalThis.__apiImpl = overrides.apiImpl;
}

test('[TEST] 2-1: LiveCardRow는 pending인 after_booking 답장·미확인 상담 요약 카드를 이미 확정됨으로 덮어쓰지 않아요', () => {
  resetAsk({
    storage: { 'yuchion.ask.v2.t1': JSON.stringify([{ id: 1, q: '상담 요청 확인해 줘', tasks: ['consult'], day: '2026-12-30' }]) },
    cards: [
      { id: 'card-after', request_id: 'req-1', kind: 'reply_draft', child_name: '하늘', request_type: 'consultation', title: '상담 후속 글' },
      { id: 'card-sum', request_id: 'req-2', kind: 'consult_summary', child_name: '가온', request_type: 'consultation', title: '상담 요약' },
    ],
    cardDetails: {
      'card-after': { card: { version: 1, status: 'pending', kind: 'reply_draft', my_turn: true }, request: { id: 'req-1', status: 'sent_or_booked' }, parent_choices: [] },
      'card-sum': { card: { version: 1, status: 'pending', kind: 'consult_summary', my_turn: true }, request: { id: 'req-2', status: 'completed' }, parent_choices: [] },
    },
  });
  const tree = mountApp(AskV2)();
  const txt = textOf(tree);
  assert.doesNotMatch(txt, /이미 확정된 상담이에요/, 'pending인 후속 글 카드를 확정 완료로 덮어쓰면 안 돼요');
  assert.doesNotMatch(txt, /처리를 마친 글이에요/, 'pending인 상담 요약 카드를 완료로 덮어쓰면 안 돼요');
  assert.ok(find(tree, (n) => n.props?.to === '/teacher/inbox/card-after'), '후속 글 링크는 받은함 카드로 유지돼야 해요');
  assert.ok(find(tree, (n) => n.props?.to === '/teacher/inbox/card-sum'), '요약 링크는 받은함 카드로 유지돼야 해요');
});

test('[TEST] 2-2: LiveWaitRow는 other_teacher·director_review·assigning·on_hold인 awaiting_review를 내 확인 차례로 덮어쓰지 않아요', () => {
  resetAsk({
    storage: { 'yuchion.ask.v2.t1': JSON.stringify([{ id: 1, q: '상담 요청 확인해 줘', tasks: ['consult'], day: '2026-12-30' }]) },
    consults: [
      { id: 'req-other', type: 'consultation', title: '마루 상담', status: 'awaiting_review', status_label: '검토 대기', child_name: '마루', waiting_state: 'other_teacher', waiting_card_id: 'card-other' },
      { id: 'req-dir', type: 'consultation', title: '하늘 상담', status: 'awaiting_review', status_label: '검토 대기', child_name: '하늘', waiting_state: 'director_review', waiting_card_id: 'card-dir' },
      { id: 'req-hold', type: 'consultation', title: '새봄 상담', status: 'awaiting_review', status_label: '보류', child_name: '새봄', waiting_state: 'on_hold', waiting_card_id: 'card-hold' },
    ],
    reqDetails: {
      'req-other': { request: { id: 'req-other', status: 'awaiting_review' } },
      'req-dir': { request: { id: 'req-dir', status: 'awaiting_review' } },
      'req-hold': { request: { id: 'req-hold', status: 'awaiting_review' } },
    },
    cardDetails: {
      'card-other': { card: { version: 1, status: 'pending', kind: 'consult_slots', my_turn: false, assignee: { id: 't2', role: 'teacher' } }, request: { id: 'req-other', status: 'awaiting_review' }, parent_choices: [] },
      'card-dir': { card: { version: 1, status: 'pending', kind: 'consult_slots', my_turn: false, assignee: { id: 'd1', role: 'director' } }, request: { id: 'req-dir', status: 'awaiting_review' }, parent_choices: [] },
      'card-hold': { card: { version: 1, status: 'on_hold', kind: 'consult_slots', my_turn: true, assignee: { id: 't1', role: 'teacher' } }, request: { id: 'req-hold', status: 'awaiting_review' }, parent_choices: [] },
    },
  });
  const tree = mountApp(AskV2)();
  const txt = textOf(tree);
  assert.doesNotMatch(txt, /보호자가 시간을 골랐어요 · 확인해 주세요/, '남이 맡았거나 보류인 상담을 내 확인 차례로 덮어쓰면 안 돼요');
  assert.match(txt, /다른 선생님이 확인하는 중/);
  assert.match(txt, /원장님이 확인하는 중/);
  assert.match(txt, /보류해 둔 상담/);
});

test('[TEST] 2-2b: choosing_slots였던 상담이 실제로 보호자 선택 뒤 내 차례가 되면 확인 안내와 받은함 카드 링크로 바뀌어요', () => {
  resetAsk({
    storage: { 'yuchion.ask.v2.t1': JSON.stringify([{ id: 1, q: '상담 요청 확인해 줘', tasks: ['consult'], day: '2026-12-30' }]) },
    consults: [
      { id: 'req-choose', type: 'consultation', title: '다온 상담', status: 'needs_info', status_label: '선택 대기', child_name: '다온', waiting_state: 'choosing_slots', waiting_card_id: 'card-choose' },
    ],
    reqDetails: { 'req-choose': { request: { id: 'req-choose', status: 'needs_info' } } },
    cardDetails: {
      'card-choose': { card: { version: 1, status: 'pending', kind: 'consult_slots', my_turn: true, assignee: { id: 't1', role: 'teacher' } }, request: { id: 'req-choose', status: 'awaiting_review' }, parent_choices: [{ slot_id: 1, period: { start: '2027-01-05T01:00:00Z', end: '2027-01-05T01:30:00Z' }, room: '상담실' }] },
    },
  });
  const r1 = mountApp(AskV2);
  assert.match(textOf(r1()), /보호자가 시간을 고르는 중/);

  // 보호자가 시간을 골라 awaiting_review로 전환
  globalThis.__reqDetails['req-choose'] = { request: { id: 'req-choose', status: 'awaiting_review' } };
  const tree2 = mountApp(AskV2)();
  assert.match(textOf(tree2), /보호자가 시간을 골랐어요 · 확인해 주세요/);
  assert.ok(find(tree2, (n) => n.props?.to === '/teacher/inbox/card-choose'), '확정 단추가 있는 받은함 카드 경로로 바뀌어야 해요');
});

test('[TEST] 3번: 어제 대화는 복원되지 않고, today·notes는 스냅샷으로 영구 고정되지 않으며, 계정/반 변경 시 즉시 비워져요', () => {
  // 1) 어제 날짜 턴은 오늘 열었을 때 비워짐
  resetAsk({
    today: '2026-12-31',
    storage: {
      'yuchion.ask.v2.t1': JSON.stringify([
        { id: 1, q: '어제 질문', a: '어제 답', day: '2026-12-30' },
      ]),
    },
  });
  const treeNextDay = mountApp(AskV2)();
  assert.doesNotMatch(textOf(treeNextDay), /어제 질문|어제 답/, '어제 대화는 다음 날 복원되면 안 돼요');

  // 2) today·notes는 snapshot으로 영구 고정되지 않아 최신 데이터를 다시 보여 줘요
  resetAsk({
    today: '2026-12-30',
    storage: { 'yuchion.ask.v2.t1': JSON.stringify([{ id: 1, q: '알림장 초안 확인해 줘', tasks: ['notes'], day: '2026-12-30' }]) },
    notes: [{ id: 'n1', child_id: 'k1', status: 'needs_check', open_checks: [{ id: 'o1', problem: '확인' }] }],
    kids: [{ id: 'k1', display_name: '하늘' }],
  });
  assert.match(textOf(mountApp(AskV2)()), /하늘이의 초안은 확인이 필요해요/);
  globalThis.__notes = [{ id: 'n1', child_id: 'k1', status: 'sent', open_checks: [] }];
  assert.match(textOf(mountApp(AskV2)()), /오늘 알림장은 1명 모두 보냈어요/, 'notes는 스냅샷 고정 없이 현재 상태를 반영해야 해요');

  // 3) 같은 마운트 안에서 담당 반(classroom_ids)이 바뀌면 1프레임도 이전 반 대화를 보이지 않고 초기화돼요
  resetAsk({
    today: '2026-12-30',
    user: { id: 't1', org_id: 'o1', role: 'teacher', classroom_ids: ['c1'] },
    storage: { 'yuchion.ask.v2.t1': JSON.stringify([{ id: 1, q: '옛 반 아이 근황', a: '옛 반 관찰 기록', day: '2026-12-30' }]) },
  });
  const render = mountApp(AskV2);
  assert.match(textOf(render()), /옛 반 관찰 기록/);
  // 담당 반 변경 + sessionStorage 비워짐
  globalThis.sessionStorage.removeItem('yuchion.ask.v2.t1');
  globalThis.__sessionUser = { id: 't1', org_id: 'o1', role: 'teacher', classroom_ids: ['c2'] };
  assert.doesNotMatch(textOf(render()), /옛 반 관찰 기록/, '반 변경 즉시 이전 반 대화가 사라져야 해요');
});

test('[TEST] 3번(session): 로그아웃과 반 변경(forget)에서 yuchion.ask.* 대화 키를 지워요', async () => {
  const { SessionProvider, useSession } = await fixture(`export { SessionProvider, useSession } from '@/app/session';`, {
    react: `export * from 'react';
      export const useState = (v) => globalThis.__hooks.state(v);
      export const useEffect = (fn, deps) => globalThis.__hooks.effect(fn, deps);
      export const createContext = (def) => ({ Provider: ({ value, children }) => { globalThis.__ctxVal = value; return children; }, _def: def });
      export const useContext = () => globalThis.__ctxVal;`,
    '@tanstack/react-query': `export const useQuery = () => ({ data: globalThis.__meData }); export const useQueryClient = () => ({ clear: () => { globalThis.__qcCleared = (globalThis.__qcCleared ?? 0) + 1; }, invalidateQueries: () => {} });`,
    '@/api/client': `export const api = () => Promise.resolve({}); export const getRefresh = () => null; export const refreshSession = () => Promise.resolve(null); export const serverUp = () => Promise.resolve(true); export const setRefresh = () => {}; export const setToken = () => {};`,
    '@/api/account': `export const switchMembership = () => Promise.resolve({});`,
    '@/components/RestoreFailed': `export const RestoreFailed = () => null;`,
    '@/app/push': `export const dropPush = () => {};`,
    '@/lib/draft': `export const DRAFT_PREFIX = "yuchion.draft.";`,
    '@/lib/busRun': `export const BUS_RUN_KEY = "yuchion.bus.run";`,
  });
  globalThis.window = { addEventListener: () => {}, removeEventListener: () => {}, setInterval: () => 1, clearInterval: () => {} };
  globalThis.localStorage = makeStorage({});
  globalThis.sessionStorage = makeStorage({
    'yuchion.user': JSON.stringify({ id: 't1', role: 'teacher', display_name: '담임', org_id: 'o1', classroom_ids: ['c1'] }),
    'yuchion.ask.v2.t1': JSON.stringify([{ id: 1, q: '하늘이 요즘 어때?', a: '관찰 기록', day: '2026-12-30' }]),
    'yuchion.ask.v2.t1.at': '{"id":"1","top":0}',
    'yuchion.v2.buddy.p1.c1.main': '{"turns":[]}',
  });
  globalThis.__meData = undefined;
  globalThis.__qcCleared = 0;

  let session;
  const Probe = () => { session = useSession(); return null; };
  const render = mountApp(() => ({ type: SessionProvider, props: { children: { type: Probe, props: {}, key: null } }, key: null }));
  render();
  session.signOut();
  assert.equal(globalThis.sessionStorage.getItem('yuchion.ask.v2.t1'), null, '로그아웃 시 선생님 AI 대화가 지워져야 해요');
  assert.equal(globalThis.sessionStorage.getItem('yuchion.ask.v2.t1.at'), null, '로그아웃 시 스크롤 위치도 지워져야 해요');
  assert.equal(globalThis.sessionStorage.getItem('yuchion.v2.buddy.p1.c1.main'), null, '로그아웃 시 보호자 대화도 지워져야 해요');
});

test('[TEST] 5번: 확정 후 request·consult-requests·v2-home-cards·staff reviews 캐시를 무효화하고, 로딩·오류·다중 턴 라디오 name 충돌을 막아요', async () => {
  const SLOT = { start: '2027-01-05T05:30:00Z', end: '2027-01-05T06:00:00Z' };
  const detail = {
    card: { version: 2, status: 'pending', kind: 'consult_slots', my_turn: true, assignee: { id: 't1', display_name: '담임', role: 'teacher' } },
    request: { id: 'req-1', status: 'awaiting_review' },
    parent_choices: [{ slot_id: 7, period: SLOT, room: '상담실' }],
    requested_mode: null,
    director_instruction: null,
  };

  // 1) 다중 턴에 같은 상담 카드가 나와도 라디오 name이 턴별로 달라야 해요
  resetAsk({
    storage: {
      'yuchion.ask.v2.t1': JSON.stringify([
        { id: 1, q: '상담 요청 확인해 줘', tasks: ['consult'], day: '2026-12-30' },
        { id: 2, q: '상담 요청 확인해 줘', tasks: ['consult'], day: '2026-12-30' },
      ]),
    },
    cards: [{ id: 'c0', request_id: 'req-1', kind: 'consult_slots', child_name: '하늘', request_type: 'consultation', title: '상담' }],
    cardDetails: { c0: detail },
    mine: 1,
  });
  const treeMulti = mountApp(AskV2)();
  const radios = findAll(treeMulti, (n) => n.type === 'input' && n.props?.type === 'radio');
  assert.equal(radios.length, 2);
  assert.notEqual(radios[0].props.name, radios[1].props.name, '서로 다른 턴의 라디오 name이 충돌하면 안 돼요');

  // 2) mine/reviews 로딩 중에는 '현재 상태를 확인한 뒤' 오안내를 깜빡이지 않아요
  resetAsk({
    storage: { 'yuchion.ask.v2.t1': JSON.stringify([{ id: 1, q: '상담 요청 확인해 줘', tasks: ['consult'], day: '2026-12-30' }]) },
    cards: [{ id: 'c0', request_id: 'req-1', kind: 'consult_slots', child_name: '하늘', request_type: 'consultation', title: '상담' }],
    cardDetails: { c0: detail },
    mine: undefined,
    mineFetching: true,
  });
  const txtLoading = textOf(mountApp(AskV2)());
  assert.doesNotMatch(txtLoading, /현재 상태를 확인한 뒤 시간을 확정할 수 있어요/, '로딩 중 오안내가 깜빡이면 안 돼요');

  // 3) mine/reviews 오류 시 '다시 불러오기' 단추로 재시도할 수 있어요
  resetAsk({
    storage: { 'yuchion.ask.v2.t1': JSON.stringify([{ id: 1, q: '상담 요청 확인해 줘', tasks: ['consult'], day: '2026-12-30' }]) },
    cards: [{ id: 'c0', request_id: 'req-1', kind: 'consult_slots', child_name: '하늘', request_type: 'consultation', title: '상담' }],
    cardDetails: { c0: detail },
    mine: undefined,
    mineError: true,
  });
  const treeErr = mountApp(AskV2)();
  const retryBtn = find(treeErr, (n) => n.type === 'button' && textOf(n) === '다시 불러오기');
  assert.ok(retryBtn, '상태 확인 오류 시 다시 불러오기 단추가 있어야 해요');
  retryBtn.props.onClick();
  assert.ok(globalThis.__mineRetried > 0);

  // 4) 확정 성공 시 상담·홈·검토 캐시를 모두 무효화해요 (ask-cards는 유지)
  resetAsk({
    storage: { 'yuchion.ask.v2.t1': JSON.stringify([{ id: 1, q: '상담 요청 확인해 줘', tasks: ['consult'], day: '2026-12-30' }]) },
    cards: [{ id: 'c0', request_id: 'req-1', kind: 'consult_slots', child_name: '하늘', request_type: 'consultation', title: '상담' }],
    cardDetails: { c0: detail },
    mine: 1,
    apiImpl: async () => ({ booking: { id: 'b1' } }),
  });
  const renderBook = mountApp(AskV2);
  const btn = find(renderBook(), (n) => n.type === 'button' && textOf(n) === '이 시간으로 확정');
  btn.props.onClick();
  for (let i = 0; i < 8; i++) await Promise.resolve();
  const keys = globalThis.__invalidated.map((k) => k?.join(':'));
  assert.ok(keys.some((k) => k?.startsWith('request')), 'request 캐시를 무효화해야 해요');
  assert.ok(keys.some((k) => k === 'consult-requests'), 'consult-requests 캐시를 무효화해야 해요');
  assert.ok(keys.some((k) => k === 'v2-home-cards'), 'v2-home-cards 캐시를 무효화해야 해요');
  assert.ok(keys.some((k) => k === 'staff:reviews'), 'staff reviews 캐시를 무효화해야 해요');
  assert.ok(!keys.some((k) => k?.startsWith('ask-cards')), 'ask-cards는 유지해야 해요');
});

test('[TEST] 7번: task_keys가 있는 응답에서 display_answer가 빠져도 카드 아래에 answer 문구를 중복 렌더하지 않아요', () => {
  const turn = answerTurn({ answer: '상담 요청을 확인해 볼게요.', task_keys: ['consult'] });
  assert.deepEqual(turn.tasks, ['consult']);
  assert.equal(turn.a, '', 'display_answer가 생략돼도 answer로 폴백하지 않아야 해요');
});

const { default: Buddy } = await fixture(`export { default } from '@/v2/parent/BuddyV2';`, {
  react: `export * from 'react';
    export const useState = (v) => globalThis.__hooks.state(v);
    export const useRef = (v) => globalThis.__hooks.ref(v);
    export const useEffect = (fn, deps) => globalThis.__hooks.effect(fn, deps);
    export const useLayoutEffect = () => {};
    export const useMemo = (f) => f();`,
  '@tanstack/react-query': `export const useQuery = (opts) => globalThis.__buddyQuery(opts);
    export const useMutation = () => ({ mutate: () => {} });
    export const useQueryClient = () => ({
      getQueryData: (k) => (k?.[0] === 'request' ? globalThis.__buddyDetails?.[k[1]] : undefined),
      invalidateQueries: () => {},
    });`,
  'react-router': `export const useSearchParams = () => [new URLSearchParams('')];`,
  '@/api/client': `export class ApiError extends Error {};
    export const api = (url, init) => {
      (globalThis.__buddyApi ??= []).push([url, init]);
      return globalThis.__buddyApiImpl ? globalThis.__buddyApiImpl(url, init) : Promise.resolve({});
    };`,
  '@/api/notes': `export const useNoteReply = () => ({});`,
  '@/api/requests': `export const TYPE_LABEL = { inquiry: "문의", consultation: "상담", complaint: "민원", medication: "투약", pickup: "하원" };
    export const useMyRequests = () => ({ data: { items: globalThis.__myReqs ?? [] }, isError: !!globalThis.__myReqsError, refetch: () => { globalThis.__myReqsRetried = (globalThis.__myReqsRetried ?? 0) + 1; return Promise.resolve(); } });
    export const usePickupGuardians = () => ({});
    export const useCreateRequest = () => ({ mutate: () => {} });
    export const addToSent = (id, body) => { (globalThis.__attached ??= []).push([id, body]); return Promise.resolve({}); };`,
  '@/api/staff': `export const kstDate = () => "2026-12-30";`,
  '@/features/parent/RequestDetailPage': `export const RequestThread = () => null;`,
  '@/v2/parent/data': `export const useChild = () => ({ child: { id: "c1", display_name: "하늘" }, kids: [{ id: "c1", display_name: "하늘" }], pick: () => {} });
    export const useNotesOn = () => ({});
    export const useBookedConsults = () => ({ coming: [], start: () => null, isOver: () => false, loading: !!globalThis.__consultsLoading });
    export const md = (x) => x; export const ro = (x) => x; export const isOpen = () => true; export const BUDDY = "";`,
  '@/v2/parent/BuddyFound': `export const dayFull = (x) => x; export const dayName = (x) => x; export const spans = (x) => x.join(); export const Found = () => null; export const remainingLine = () => "";`,
  '@/v2/parent/careDays': `export const readDays = async () => null; export const daysOf = () => ["2026-12-30"]; export const whenOf = () => ({}); export const changedLine = () => ""; export const DayPick = () => null; export const ClosedNote = () => null;`,
  '@/v2/parent/ParentV2Layout': `export const Ic = { up: null };`,
  '@/v2/parent/OrgCall': `export const OrgCallCard = () => ({ type: "a", props: { href: "tel:0200009202", children: "원에 전화하기" } });`,
  '@/v2/parent/Todo': `const ENDED = new Set(["rejected", "cancelled"]); export const statusKind = (r) => ENDED.has(r.status) ? "off" : r.status === "completed" ? "done" : r.next_action ? "me" : "wait";`,
});

function resetBuddy(overrides = {}) {
  globalThis.__myReqs = overrides.myReqs ?? [];
  globalThis.__myReqsError = !!overrides.myReqsError;
  globalThis.__myReqsRetried = 0;
  globalThis.__buddyDetails = overrides.details ?? {};
  globalThis.__detailError = !!overrides.detailError;
  globalThis.__detailRetried = 0;
  globalThis.__notisPending = !!overrides.notisPending;
  globalThis.__consultsLoading = !!overrides.consultsLoading;
  globalThis.__buddyApi = [];
  globalThis.__buddyApiImpl = overrides.apiImpl;
  globalThis.__attached = [];
  globalThis.__buddyQuery = ({ queryKey }) => {
    if (queryKey[0] === 'request') {
      return {
        data: globalThis.__buddyDetails[queryKey[1]],
        isPending: false,
        isError: globalThis.__detailError,
        refetch: () => { globalThis.__detailRetried += 1; return Promise.resolve(); },
      };
    }
    if (queryKey[0] === 'notifications') {
      return { data: { items: overrides.notis ?? [], total: (overrides.notis ?? []).length }, isPending: globalThis.__notisPending, isError: false };
    }
    return { data: undefined, isPending: false, isError: false };
  };
}

test('[TEST] 6-1: 요청 목록 실패와 접힌 카드 상세 실패를 침묵하지 않고 다시 불러오기로 안내해요', () => {
  resetBuddy({ myReqsError: true });
  const tree1 = mountApp(Buddy)();
  assert.match(textOf(tree1), /불러오지 못했어요/);
  const btn1 = find(tree1, (n) => n.type === 'button' && textOf(n) === '다시 불러오기');
  assert.ok(btn1);
  btn1.props.onClick();
  assert.equal(globalThis.__myReqsRetried, 1);

  resetBuddy({
    myReqs: [{ id: 'r-1', child_id: 'c1', type: 'inquiry', title: '문의', status: 'assigned', status_label: '확인 중', updated_at: '2026-12-30T09:00:00+09:00', next_action: null, hold_until: null }],
    detailError: true,
  });
  const tree2 = mountApp(Buddy)();
  assert.match(textOf(tree2), /불러오지 못했어요/, '접힌 상태에서도 상세 실패 안내가 보여야 해요');
  const btn2 = find(tree2, (n) => n.type === 'button' && textOf(n) === '다시 불러오기');
  assert.ok(btn2);
  btn2.props.onClick();
  assert.equal(globalThis.__detailRetried, 1);
});

test('[TEST] 6-2·6-3: 되물음 표시·중복 버튼 통합·후속 질문 옛 답장 숨김·로딩 보류·되물음 입력창 이어 붙이기', async () => {
  // 1) 되물음(needs_info) 문의: '선생님 확인 요청' 머리글 + '이어서 말하기' 단추
  resetBuddy({
    myReqs: [{ id: 'r-ask', child_id: 'c1', type: 'inquiry', title: '준비물 문의', status: 'needs_info', status_label: '추가 확인 필요', updated_at: '2026-12-30T09:00:00+09:00', next_action: '정보를 더 알려 주세요', hold_until: null }],
    details: {
      'r-ask': {
        request: { id: 'r-ask', type: 'inquiry', title: '준비물 문의', status: 'needs_info', status_label: '추가 확인 필요', body: '내일 준비물이 뭐예요?', missing_fields: [], parent_confirmed_at: null, created_at: '2026-12-30T08:00:00+09:00', updated_at: '2026-12-30T09:00:00+09:00', hold_until: null },
        messages: [
          { id: 1, sender_type: 'user', sender_role: 'parent', body: '내일 준비물이 뭐예요?', created_at: '2026-12-30T08:00:00+09:00' },
          { id: 2, sender_type: 'user', sender_role: 'teacher', body: '소풍 준비물 말씀이신가요?', created_at: '2026-12-30T09:00:00+09:00' },
        ],
        timeline: [],
      },
    },
  });
  const txtAsk = textOf(mountApp(Buddy)());
  assert.match(txtAsk, /선생님 확인 요청/, '되물음 머리글이 선생님 답장이 아니라 선생님 확인 요청이어야 해요');
  assert.doesNotMatch(txtAsk, /선생님 답장/);
  assert.match(txtAsk, /이어서 말하기/, '되물음 주 버튼이 이어서 말하기여야 해요');

  // 2) 슬롯 없는 상담 되물음(question): '시간 고르기'가 아니라 '이어서 말하기' + '답장하기'
  resetBuddy({
    myReqs: [{ id: 'r-con-q', child_id: 'c1', type: 'consultation', title: '상담 신청', status: 'needs_info', status_label: '희망 시간 확인', updated_at: '2026-12-30T09:00:00+09:00', next_action: '희망 시간을 알려 주세요', hold_until: null }],
    details: {
      'r-con-q': {
        request: { id: 'r-con-q', type: 'consultation', title: '상담 신청', status: 'needs_info', status_label: '희망 시간 확인', body: '상담하고 싶어요.', missing_fields: [], parent_confirmed_at: null, created_at: '2026-12-30T08:00:00+09:00', updated_at: '2026-12-30T09:00:00+09:00', hold_until: null },
        messages: [
          { id: 1, sender_type: 'user', sender_role: 'parent', body: '상담하고 싶어요.', created_at: '2026-12-30T08:00:00+09:00' },
          { id: 2, sender_type: 'user', sender_role: 'teacher', body: '편하신 요일과 시간대를 알려 주세요.', created_at: '2026-12-30T09:00:00+09:00' },
        ],
        consultation: { slots: [], booking: null, question: '편하신 요일과 시간대를 알려 주세요.' },
        timeline: [],
      },
    },
  });
  const treeConQ = mountApp(Buddy)();
  const txtConQ = textOf(treeConQ);
  assert.doesNotMatch(txtConQ, /시간 고르기/);
  assert.match(txtConQ, /이어서 말하기/);
  assert.equal(find(treeConQ, (n) => n.type === 'button' && textOf(n) === '답장하기'), undefined, '이어서 말하기와 같은 동작의 중복 답장하기 버튼을 두지 않아야 해요');

  // 3) 미확인 민원(canConfirm): 중복 버튼 없이 '답장 확인하기' 하나만 표시
  resetBuddy({
    myReqs: [{ id: 'r-comp', child_id: 'c1', type: 'complaint', title: '민원', status: 'sent_or_booked', status_label: '답변 도착', updated_at: '2026-12-30T09:00:00+09:00', next_action: '답변을 확인해 주세요', hold_until: null }],
    details: {
      'r-comp': {
        request: { id: 'r-comp', type: 'complaint', title: '민원', status: 'sent_or_booked', status_label: '답변 도착', body: '불편했어요.', missing_fields: [], parent_confirmed_at: null, created_at: '2026-12-30T08:00:00+09:00', updated_at: '2026-12-30T09:00:00+09:00', hold_until: null },
        messages: [
          { id: 1, sender_type: 'user', sender_role: 'parent', body: '불편했어요.', created_at: '2026-12-30T08:00:00+09:00' },
          { id: 2, sender_type: 'user', sender_role: 'teacher', body: '바로 조치했어요.', created_at: '2026-12-30T09:00:00+09:00' },
        ],
        timeline: [],
      },
    },
  });
  const treeComp = mountApp(Buddy)();
  assert.ok(find(treeComp, (n) => n.type === 'button' && textOf(n) === '답장 확인하기'));
  assert.equal(find(treeComp, (n) => n.type === 'button' && textOf(n) === '답장과 대화 보기'), undefined, '같은 동작의 중복 버튼을 두지 않아야 해요');

  // 4) 후속 질문 대기 시 옛 답장을 새 답장처럼 보이지 않고 마지막 보호자 글을 보여 줘요
  resetBuddy({
    myReqs: [{ id: 'r-follow', child_id: 'c1', type: 'inquiry', title: '준비물 문의', status: 'awaiting_review', status_label: '선생님 확인 중', updated_at: '2026-12-30T10:00:00+09:00', next_action: null, hold_until: null }],
    details: {
      'r-follow': {
        request: { id: 'r-follow', type: 'inquiry', title: '준비물 문의', status: 'awaiting_review', status_label: '선생님 확인 중', body: '처음 질문이에요.', missing_fields: [], parent_confirmed_at: null, created_at: '2026-12-30T08:00:00+09:00', updated_at: '2026-12-30T10:00:00+09:00', hold_until: null },
        messages: [
          { id: 1, sender_type: 'user', sender_role: 'parent', body: '처음 질문이에요.', created_at: '2026-12-30T08:00:00+09:00' },
          { id: 2, sender_type: 'user', sender_role: 'teacher', body: '이전 선생님 답장이에요.', created_at: '2026-12-30T09:00:00+09:00' },
          { id: 3, sender_type: 'user', sender_role: 'parent', body: '우산도 챙겨야 하나요?', created_at: '2026-12-30T10:00:00+09:00' },
        ],
        timeline: [],
      },
    },
  });
  const txtFollow = textOf(mountApp(Buddy)());
  assert.match(txtFollow, /우산도 챙겨야 하나요\?/);
  assert.doesNotMatch(txtFollow, /이전 선생님 답장이에요/, '후속 질문 대기 중 옛 답장을 노출하면 안 돼요');

  // 5) 알림/상담 로딩 중에는 카드 노출을 보류해 깜빡임을 막아요
  resetBuddy({
    myReqs: [{ id: 'r-load', child_id: 'c1', type: 'inquiry', title: '로딩 테스트', status: 'assigned', status_label: '확인 중', updated_at: '2026-12-30T09:00:00+09:00', next_action: null, hold_until: null }],
    notisPending: true,
  });
  assert.doesNotMatch(textOf(mountApp(Buddy)()), /로딩 테스트/, 'notisPending 동안은 카드를 보류해야 해요');

  // 6) 되물음 카드가 펼쳐진 첫 화면에서 바로 아래 입력창에 답하면 just_sent가 넘어가 기존 요청에 붙어요
  resetBuddy({
    myReqs: [{ id: 'r-ask2', child_id: 'c1', type: 'inquiry', title: '체온 문의', status: 'needs_info', status_label: '추가 확인 필요', updated_at: '2026-12-30T09:00:00+09:00', next_action: '정보를 더 알려 주세요', hold_until: null }],
    details: {
      'r-ask2': {
        request: { id: 'r-ask2', type: 'inquiry', title: '체온 문의', status: 'needs_info', status_label: '추가 확인 필요', body: '열이 나는 것 같아요.', missing_fields: [], parent_confirmed_at: null, created_at: '2026-12-30T08:00:00+09:00', updated_at: '2026-12-30T09:00:00+09:00', hold_until: null },
        messages: [
          { id: 1, sender_type: 'user', sender_role: 'parent', body: '열이 나는 것 같아요.', created_at: '2026-12-30T08:00:00+09:00' },
          { id: 2, sender_type: 'user', sender_role: 'teacher', body: '체온이 몇 도였나요?', created_at: '2026-12-30T09:00:00+09:00' },
        ],
        timeline: [],
      },
    },
    apiImpl: async (url, init) => {
      if (url === '/api/v1/parent/ask') return { source: 'ai', look: [], send: null, adds_to_sent: true, risk_level: 'normal' };
      return {};
    },
  });
  const renderBuddy = mountApp(Buddy);
  let t = renderBuddy();
  const inp = find(t, (n) => n.type === 'input' && n.props?.['aria-label'] === '유치온 친구에게 말하기');
  inp.props.onChange({ target: { value: '37.8도였어요.' } });
  t = renderBuddy();
  find(t, (n) => n.type === 'form').props.onSubmit({ preventDefault() {} });
  for (let i = 0; i < 8; i++) await Promise.resolve();
  const askCall = globalThis.__buddyApi.find(([u]) => u === '/api/v1/parent/ask');
  assert.ok(askCall, 'parent/ask를 호출해야 해요');
  assert.equal(JSON.parse(askCall[1].body).just_sent?.teacher_asked, true, '되물음 요청이 just_sent로 넘어가야 해요');
  assert.deepEqual(globalThis.__attached, [['r-ask2', '37.8도였어요.']], '기존 되물음 요청에 이어 붙어야 해요');
});
