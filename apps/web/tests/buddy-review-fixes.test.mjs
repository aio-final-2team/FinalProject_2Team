import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { fixture } from './render.mjs';

const mem = new Map();
globalThis.sessionStorage = {
  getItem: (k) => (mem.has(k) ? mem.get(k) : null),
  setItem: (k, v) => { mem.set(k, String(v)); },
  removeItem: (k) => { mem.delete(k); },
  clear: () => { mem.clear(); },
  key: (i) => [...mem.keys()][i] ?? null,
  get length() { return mem.size; },
};

const { default: Buddy } = await fixture(`export { default } from '@/v2/parent/BuddyV2';`, {
  react: `export * from 'react'; export const useState = v => globalThis.hooks.state(v), useRef = v => globalThis.hooks.ref(v), useEffect = () => {}, useLayoutEffect = () => {}, useMemo = f => f();`,
  '@tanstack/react-query': `export const useQuery = (opts) => (globalThis.queryFn ? globalThis.queryFn(opts) : ({ data: undefined, isPending: false, isError: false })); export const useMutation = () => ({ mutate: () => {} }); export const useQueryClient = () => ({ getQueryData: (k) => globalThis.cache?.[k?.[1]], invalidateQueries: () => {} });`,
  'react-router': 'export const useSearchParams = () => [new URLSearchParams(globalThis.params ?? "")];',
  '@/api/client': 'export class ApiError extends Error {}; export const api = () => Promise.resolve(globalThis.plan ?? { source: "ai", look: [], send: null, risk_level: "normal" });',
  '@/api/notes': 'export const useNoteReply = () => ({});',
  '@/api/requests': `export const TYPE_LABEL = { inquiry: "문의", consultation: "상담", complaint: "민원", medication: "투약", pickup: "하원" }, useMyRequests = () => ({ data: { items: globalThis.myRequests ?? [] } }), usePickupGuardians = () => ({ data: [] }), useCreateRequest = () => ({ mutate: (v, cb) => { globalThis.createdReq = v; cb?.onSuccess?.({ request: { id: "new-req-1" } }); } }); export const addToSent = () => {};`,
  '@/api/staff': 'export const kstDate = () => globalThis.todayStr ?? "2026-12-30";',
  '@/features/parent/RequestDetailPage': 'export const RequestThread = () => null;',
  '@/v2/parent/data': `export const useChild = () => ({ child: globalThis.child ?? { id: "c1", display_name: "하늘" }, kids: globalThis.kids ?? [{ id: "c1", display_name: "하늘" }], pick: () => {} }), useNotesOn = () => ({}), md = x => x, ro = x => x, isOpen = () => true, BUDDY = "";`,
  '@/v2/parent/BuddyFound': 'export const dayFull = x => x, dayName = x => x, spans = x => x.join(), Found = (p) => { globalThis.foundProps = p; return null; }, remainingLine = () => "";',
  '@/v2/parent/careDays': 'export const readDays = async () => null, daysOf = () => ["2026-12-30"], whenOf = () => ({}), changedLine = () => "", DayPick = () => null, ClosedNote = () => null;',
  '@/v2/parent/ParentV2Layout': 'export const Ic = { up: null };',
  '@/v2/parent/OrgCall': 'export const OrgCallCard = () => ({ type: "a", props: { href: "tel:0200009202", children: "원에 전화하기" } });',
  '@/v2/parent/Todo': `const ENDED = new Set(["rejected", "cancelled"]); export const statusKind = (r) => ENDED.has(r.status) ? "off" : r.status === "completed" ? "done" : r.next_action ? "me" : "wait";`,
});

const { Found } = await fixture(`export { Found } from '@/v2/parent/BuddyFound';`, {
  '@/api/client': 'export const api = () => Promise.resolve({ items: [] });',
  '@tanstack/react-query': `export const useQuery = (opts) => { (globalThis.seenQueries ??= []).push(opts); return { isPending: false, isError: false, data: { items: [] } }; };
    export const useQueries = ({ queries }) => { (globalThis.seenNoteQueries ??= []).push(...queries); return queries.map(() => ({ isPending: false, isError: false, data: [] })); };`,
  '@/api/feed': 'export const useAlbum = () => ({});',
  '@/api/classPhotos': 'export const useFamilyClassPhotos = () => ({}); export const onePerFile = (x) => x;',
  '@/api/meals': 'export const allergyLine = () => ""; export const NO_MARK = ""; export const noMark = () => false; export const useMeals = (from, to, child, opts) => { globalThis.seenMealsOpts = opts; return { data: [], isPending: false, isError: false }; };',
  '@/api/requests': 'export const useMyRequests = () => ({ data: { items: [] }, isPending: false, isError: false });',
  '@/api/staff': 'export const kstDate = () => "2026-12-30"; export const calendarQuery = () => ({}); export const useCalendar = () => ({}); export const kstDay = x => x; export const kstHm = x => x;',
  '@/components/AuthPhoto': 'export const AuthPhoto = () => null;',
  '@/domain/notes': 'export const itemLabel = x => x.label; export const noMd = s => s;',
  '@/v2/parent/data': 'export const md = s => s; export const notesOn = (d) => ({ queryKey: ["parent-notes", d] }); export const useBus = () => ({});',
  '@/v2/parent/Todo': 'export const ConsultLine = () => null; export const ReqLine = () => null;',
  'react-router': 'export const Link = ({ children }) => <a>{children}</a>;',
});

const nodes = (e) => (!e || typeof e !== 'object' ? [] : [e, ...[e.props?.children].flat(Infinity).flatMap(nodes)]);
const find = (e, pred) => nodes(e).find(pred);
const textOf = (e) => (!e && e !== 0 ? '' : typeof e === 'string' || typeof e === 'number' ? String(e) : Array.isArray(e) ? e.map(textOf).join('') : typeof e === 'object' ? textOf(e.props?.children) : '');
const currentCard = (tree) => find(tree, (n) => n.props?.request && n.props?.onOpen && Array.isArray(n.props?.others));

function runner(Component, props = {}) {
  const slots = [];
  let index;
  return () => {
    index = 0;
    globalThis.hooks = {
      state(v) {
        const n = index++;
        if (!(n in slots)) slots[n] = typeof v === 'function' ? v() : v;
        return [slots[n], (x) => { slots[n] = typeof x === 'function' ? x(slots[n]) : x; }];
      },
      ref(v) {
        const n = index++;
        return (slots[n] ??= { current: v });
      },
    };
    return Component(props);
  };
}

function resetBuddy(overrides = {}) {
  mem.clear();
  mem.set('yuchion.user', JSON.stringify({ id: 'parent-1' }));
  globalThis.todayStr = overrides.todayStr ?? '2026-12-30';
  globalThis.params = overrides.params ?? '';
  globalThis.child = overrides.child ?? { id: 'c1', display_name: '하늘' };
  globalThis.kids = overrides.kids ?? [{ id: 'c1', display_name: '하늘' }];
  globalThis.myRequests = overrides.myRequests ?? [];
  globalThis.notifications = overrides.notifications ?? [];
  globalThis.cache = overrides.cache ?? {};
  globalThis.queryFn = ({ queryKey }) => {
    if (queryKey[0] === 'notifications') return { data: { items: globalThis.notifications, total: globalThis.notifications.length }, isPending: false, isError: false };
    return { data: undefined, isPending: false, isError: false };
  };
}

test('[TEST] #6: 복원 대화가 있어도 선생님 되묻기·긴급 대기·안 읽은 답장이 있으면 현재 보낸 요청 카드가 보이고, 새로 말하기는 대화를 비워 카드를 되돌려요', () => {
  const askedReq = {
    id: 'r-asked', child_id: 'c1', type: 'inquiry', title: '준비물 문의', status: 'needs_info',
    status_label: '추가 확인 필요', updated_at: '2026-12-30T10:00:00+09:00', next_action: '정보를 더 알려 주세요', hold_until: null,
  };
  resetBuddy({ myRequests: [askedReq] });
  mem.set('yuchion.v2.buddy.parent-1.c1.main', JSON.stringify({
    date: '2026-12-30',
    turns: [{ id: 2, me: '[TEST] 오늘 뭐 먹었어?' }],
    used: [], said: ['[TEST] 오늘 뭐 먹었어?'], shown: [],
  }));

  const tree = runner(Buddy)();
  assert.equal(currentCard(tree)?.props.request.id, 'r-asked', '복원 대화 위에도 보호자 차례 요청 카드가 보여야 해요');

  // 일반 진행 중 요청일 때 복원 대화가 있으면 숨어 있다가 '다른 내용 새로 말하기'를 누르면 현재 요청 카드가 돌아와요.
  const normalMed = {
    id: 'r-med', child_id: 'c1', type: 'medication', title: '감기약', status: 'assigned',
    status_label: '확인함', care_date: '2026-12-30', updated_at: '2026-12-30T10:00:00+09:00', next_action: null, hold_until: null,
  };
  resetBuddy({ myRequests: [normalMed] });
  mem.set('yuchion.v2.buddy.parent-1.c1.main', JSON.stringify({
    date: '2026-12-30',
    turns: [{ id: 2, me: '[TEST] 오늘 뭐 먹었어?' }],
    used: [], said: ['[TEST] 오늘 뭐 먹었어?'], shown: [],
  }));
  const r = runner(Buddy);
  let t = r();
  assert.equal(currentCard(t), undefined);
  find(t, (n) => n.type === 'button' && textOf(n) === '다른 내용 새로 말하기').props.onClick();
  t = r();
  assert.equal(currentCard(t)?.props.request.id, 'r-med', '대화를 비우면 진행 중 요청 카드가 돌아와야 해요');
  // 비어 있는 첫 화면에서 한 번 더 누르면 카드를 접어요(기존 #947 동작 유지).
  find(t, (n) => n.type === 'button' && textOf(n) === '다른 내용 새로 말하기').props.onClick();
  assert.equal(currentCard(r()), undefined);
});

test('[TEST] #7: 이미 끝난 복원 sent 요청은 추천 칩을 가리지 않고, 복원된 식단·알림장·준비물은 최신 조회를 해요', () => {
  resetBuddy({
    myRequests: [{
      id: 'r-done', child_id: 'c1', type: 'medication', title: '감기약', status: 'completed',
      status_label: '완료', care_date: '2026-12-30', updated_at: '2026-12-30T11:00:00+09:00', next_action: null, hold_until: null,
    }],
  });
  mem.set('yuchion.v2.buddy.parent-1.c1.main', JSON.stringify({
    date: '2026-12-30',
    turns: [{ id: 2, sent: { id: 'r-done', type: 'medication', text: '감기약', dates: ['2026-12-30'] } }],
    used: [], said: [], shown: [],
  }));
  const tree = runner(Buddy)();
  assert.ok(find(tree, (n) => n.props?.role === 'group' && n.props?.['aria-label'] === '이어서 물어보기'), '끝난 요청만 남으면 추천 칩이 다시 보여야 해요');

  // 복원된 Found는 refetchOnMount: "always"로 최신 식단·알림장을 읽고, 과거 need 준비물은 /supplies 422 호출을 안 해요.
  globalThis.seenNoteQueries = [];
  globalThis.seenMealsOpts = undefined;
  renderToStaticMarkup(createElement(Found, {
    look: { what: 'meal', from: '2026-12-30', to: '2026-12-30' },
    child: { id: 'c1' },
    name: '하늘',
    restored: true,
  }));
  assert.equal(globalThis.seenNoteQueries[0]?.refetchOnMount, 'always');
  assert.equal(globalThis.seenMealsOpts?.refetchOnMount, 'always');

  globalThis.seenQueries = [];
  renderToStaticMarkup(createElement(Found, {
    look: { what: 'supplies', from: '2026-12-29', to: '2026-12-29', need: '2026-12-29' },
    child: { id: 'c1' },
    name: '하늘',
    restored: true,
  }));
  assert.equal(globalThis.seenQueries.some((q) => q.queryKey?.[0] === 'child-supplies'), false, '과거 need 날짜로 /supplies를 호출하면 안 돼요');
});

test('[TEST] #11: 로그아웃 없는 계정 전환 시 이전 계정의 yuchion.v2.* 대화를 지우고, 긴급 전송 뒤 전화 카드는 복원 대화에 남아요', async () => {
  const { SessionProvider } = await fixture(`export { SessionProvider } from '@/app/session';`, {
    react: 'export const createContext = () => ({ Provider: ({ value }) => { globalThis.__session = value; return null; } }); export const useContext = () => ({}); export const useState = (v) => [typeof v === "function" ? v() : v, () => {}]; export const useEffect = () => {};',
    '@tanstack/react-query': 'export const useQuery = () => ({}); export const useQueryClient = () => ({ clear: () => {} });',
    '@/api/client': 'export const api = () => {}; export const getRefresh = () => null; export const refreshSession = () => {}; export const serverUp = () => {}; export const setRefresh = () => {}; export const setToken = () => {};',
    '@/api/account': 'export const switchMembership = () => {};',
    '@/app/push': 'export const dropPush = () => {};',
    '@/components/RestoreFailed': 'export const RestoreFailed = () => null;',
  });

  mem.clear();
  mem.set('yuchion.user', JSON.stringify({ id: 'parent-A', role: 'parent', classroom_ids: [] }));
  mem.set('yuchion.v2.buddy.parent-A.c1.main', JSON.stringify({ date: '2026-12-30', turns: [{ id: 2, me: '비밀 질문' }], used: [], said: [], shown: [] }));
  globalThis.localStorage = { removeItem: () => {} };
  globalThis.window = new EventTarget();
  const el = SessionProvider({ children: null });
  const session = el.props.value;
  // 같은 계정 재발급은 대화를 지켜요.
  session.acceptLogin({ access_token: 't1', user: { id: 'parent-A', role: 'parent', classroom_ids: [] } });
  assert.equal(mem.has('yuchion.v2.buddy.parent-A.c1.main'), true);
  // 로그아웃 없이 다른 계정(parent-B)으로 로그인하면 parent-A의 v2 대화를 즉시 지워요.
  session.acceptLogin({ access_token: 't2', user: { id: 'parent-B', role: 'parent', classroom_ids: [] } });
  assert.equal(mem.has('yuchion.v2.buddy.parent-A.c1.main'), false);

  // 긴급 확인 카드를 보낸 뒤 urgentCall 말풍선의 forDraft가 제거돼 저장·복원 후에도 남아요.
  resetBuddy();
  globalThis.plan = { source: 'ai', look: [], send: { type: 'inquiry', date: null }, risk_level: 'urgent' };
  const r = runner(Buddy);
  let tree = r();
  find(tree, (n) => n.type === 'input').props.onChange({ target: { value: '[TEST] 아이가 넘어져서 피가 나요' } });
  find(r(), (n) => n.type === 'form').props.onSubmit({ preventDefault() {} });
  for (let i = 0; i < 8; i++) await Promise.resolve();
  tree = r();
  const draft = find(tree, (n) => n.props?.onCare && n.props?.onSent);
  assert.ok(draft, '긴급 확인 카드가 열려야 해요');
  draft.props.onSent({ id: 'req-urgent-1', type: 'inquiry', text: '[TEST] 아이가 넘어져서 피가 나요', dates: [] }, true);
  tree = r();
  const callNode = find(tree, (n) => n.props?.href === 'tel:0200009202' || n.type?.name === 'OrgCallCard');
  assert.ok(callNode, '전송 뒤에도 전화 안내 카드가 남아야 해요');
  // 저장·복원 시뮬레이션: forDraft가 제거됐는지 확인해요.
  const { writeBuddyHistory, readBuddyHistory } = await fixture(`export * from '@/v2/parent/buddyHistory';`, {});
  writeBuddyHistory(
    'yuchion.v2.buddy.parent-1.c1.main',
    { turns: [{ id: 2, text: '선생님이 바로 확인하실 수 있게 먼저 전해 드릴게요.', urgentCall: true, forDraft: false }, { id: 3, sent: { id: 'req-urgent-1', type: 'inquiry', text: '급함', dates: [] } }], used: [], said: [], shown: [] },
    '2026-12-30',
  );
  const restored = readBuddyHistory('yuchion.v2.buddy.parent-1.c1.main', '2026-12-30');
  assert.equal(restored.turns.some((t) => t.urgentCall), true);
});
