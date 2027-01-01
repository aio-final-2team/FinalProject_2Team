import assert from 'node:assert/strict';
import test, { afterEach, beforeEach } from 'node:test';
import { fixture } from './render.mjs';

const { CardDetail, ThreadV2, renderTree, flushEffects } = await fixture(`
  export { CardDetail } from '@/features/inbox/CardDetail';
  export { default as ThreadV2 } from '@/v2/live/ThreadV2';
  import { renderToStaticMarkup } from 'react-dom/server';
  import { MemoryRouter, Route, Routes } from 'react-router';
  export function renderTree(view, props = {}, route = null) {
    let tree;
    const Capture = () => {
      const h = globalThis.__evHooks;
      h.si = 0; h.ri = 0; h.ei = 0;
      tree = view(props);
      return null;
    };
    const body = route
      ? <MemoryRouter initialEntries={[route.entry]}><Routes><Route path={route.path} element={<Capture />} /></Routes></MemoryRouter>
      : <MemoryRouter><Capture /></MemoryRouter>;
    renderToStaticMarkup(body);
    return tree;
  }
  export function flushEffects() {
    const h = globalThis.__evHooks;
    const pending = h.pending.splice(0);
    for (const run of pending) run();
  }
`, {
  react: `
    export * from 'react';
    const depsEqual = (a, b) => a && b && a.length === b.length && a.every((v, i) => Object.is(v, b[i]));
    export const useState = (first) => {
      const h = globalThis.__evHooks;
      const i = h.si++;
      if (!(i in h.states)) h.states[i] = typeof first === 'function' ? first() : first;
      return [h.states[i], (v) => { h.states[i] = typeof v === 'function' ? v(h.states[i]) : v; }];
    };
    export const useRef = (current) => {
      const h = globalThis.__evHooks;
      const i = h.ri++;
      if (!(i in h.refs)) h.refs[i] = { current };
      return h.refs[i];
    };
    export const useCallback = (fn) => fn;
    export const useEffect = (fn, deps) => {
      const h = globalThis.__evHooks;
      const i = h.ei++;
      const prev = h.effects[i];
      if (!prev || !deps || !depsEqual(prev.deps, deps)) {
        const entry = { deps, cleanup: prev?.cleanup };
        h.effects[i] = entry;
        h.pending.push(() => {
          if (typeof entry.cleanup === 'function') entry.cleanup();
          entry.cleanup = fn();
        });
      }
    };
  `,
  '@tanstack/react-query': `
    export const useQuery = ({ queryFn, enabled = true }) => {
      const data = enabled ? queryFn() : undefined;
      return { data, isLoading: false, isFetching: false, isError: false, isSuccess: true, refetch: () => {} };
    };
    export const useQueryClient = () => ({ invalidateQueries: () => Promise.resolve() });
    export const useMutation = () => ({ mutate: () => {}, mutateAsync: () => Promise.resolve(), isPending: false });
    export const useQueries = () => [];
  `,
  '@/api/client': `
    export class ApiError extends Error {}
    export const api = (url, opts) => {
      if (opts?.method === 'POST') { (globalThis.__evPosted ??= []).push({ url, body: JSON.parse(opts.body) }); return Promise.resolve({}); }
      return globalThis.__evThreadDetail;
    };
    export const uuid = () => 'fixture-key';
    export const getToken = () => '';
    export const refreshSession = () => Promise.resolve();
  `,
  '@/api/cards': `
    export const useCard = () => ({ data: globalThis.__evCard, isLoading: false, isFetching: false, isError: false, refetch: () => {} });
    export const useAllCards = () => [];
    export const useCardAction = () => ({ mutate: (arg, opts) => { (globalThis.__evActions ??= []).push(arg.body); opts?.onSuccess?.(); opts?.onSettled?.(); }, isPending: false });
    export const newKey = () => 'fixture-key';
    export const directorSpoke = () => undefined;
    export const actionLabel = () => '';
  `,
  '@/api/stream': `export const useLiveStream = () => ({ data: null, isFetching: false });`,
  '@/app/session': `export const useSession = () => ({ user: { id: 'teacher-1', role: 'teacher' } });`,
  '@/api/reviews': `
    export const useCardsOf = () => ({ data: new Map() });
    export const useFollowups = () => ({ byCard: new Map() });
    export const useStaffReviews = () => ({ list: { refetch: () => Promise.resolve({ isSuccess: false, data: [] }) }, decide: { isPending: false, mutate: () => {} } });
    export const useMyConsultation = () => ({ data: null, isFetching: false, isError: false, isSuccess: true });
    export const useReviewList = () => ({ data: [], isFetching: false, isError: false, isSuccess: true });
  `,
  '@/api/requests': `export const useRequest = () => ({ data: null }); export const useAiAnswered = () => ({ data: [], isFetching: false });`,
  '@/api/memory': `export const REASON_LABEL = {}; export const useRuleDecision = () => ({ mutate: () => {}, isPending: false });`,
  '@/components/Button': `export const Button = ({ children, onClick, disabled, ...props }) => <button onClick={onClick} disabled={disabled} {...props}>{children}</button>;`,
  '@/components/Icon': `export const Icon = () => null;`,
  '@/components/Sheet': `export const Sheet = ({ open, children }) => (open ? <div data-sheet>{children}</div> : null);`,
  '@/components/StateView': `export const SkeletonRows = () => null; export const StateView = () => null;`,
  '@/components/Tags': `export const Pill = () => null; export const StatusPill = () => null; export const TypeTag = () => null;`,
  '@/components/Toast': `export const useToast = () => () => {};`,
  '@/components/AiNote': `export const CheckLine = () => null;`,
  '@/features/inbox/ConsultDelay': `export const ConsultDelay = () => null;`,
  '@/features/inbox/Reassign': `export const Reassign = () => null;`,
  '@/features/inbox/InboxPage': `export const BackLink = () => null;`,
  '@/v2/live/Icons': `export const Back = () => null; export const Chev = () => null;`,
  '@/v2/live/media': `export const EvidenceChips = () => null;`,
  '@/v2/live/OnState': `export const OnSay = ({ say, children }) => <section>{say}{children}</section>; export const OnCard = ({ children }) => <div>{children}</div>; export const Facts = () => null; export const OnState = () => null; export const Who = () => null; export const LoadFail = () => null; export const Fail = ({ children }) => <p>{children}</p>;`,
  '@/v2/live/ThreadActions': `export const MoreMenu = () => null; export const ReasonSheet = () => null; export const dayText = () => ''; export const submitAction = () => {};`,
  '@/v2/live/ReplyPhotos': `export default () => null;`,
  '@/v2/live/Preparation': `export const Preparation = () => null;`,
  '@/v2/live/ReviewsV2': `export const ACTION = { recheck: { label: '다시 점검', done: '요청함' }, confirm: { label: '확인', done: '확인함' } }; export const STAYS = '';`,
  '@/features/reviews/ReviewsPage': `export const holdMessages = () => []; export const reasonText = () => ''; export const original = () => null; export const eventConflictLines = () => [];`,
  '@/v2/live/keepScroll': `export const useLatest = () => ({ fresh: false, down: () => {} });`,
  '@/lib/draftGuard': `export const allowDraftLeave = () => {};`,
});

const nodes = (n) => {
  if (!n || typeof n !== 'object') return [];
  if (Array.isArray(n)) return n.flatMap(nodes);
  if (typeof n.type === 'function') {
    if (n.type.name === 'Sheet' && !n.props?.open) return [];
    return nodes(n.type(n.props));
  }
  return [n, ...nodes(n.props?.children)];
};
const text = (n) => (n == null || typeof n === 'boolean' ? '' : typeof n !== 'object' ? String(n) : Array.isArray(n) ? n.map(text).join('') : text(n.props?.children));

const makeStorage = () => {
  const map = new Map();
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  };
};

const mount = () => {
  globalThis.__evHooks = { si: 0, ri: 0, ei: 0, states: [], refs: [], effects: [], pending: [] };
};
const unmount = () => {
  for (const e of globalThis.__evHooks?.effects ?? []) {
    if (typeof e?.cleanup === 'function') e.cleanup();
  }
  globalThis.__evHooks = null;
};

const renderView = (view, props, route = null) => {
  let tree = renderTree(view, props, route);
  flushEffects();
  tree = renderTree(view, props, route);
  flushEffects();
  return nodes(tree);
};

const threadPayload = (over = {}) => ({
  card: { id: 'c1', kind: 'reply_draft', status: 'pending', version: 1, summary: '장갑 문의', draft: { text: '처음 초안' }, check_result: { passed: true, issues: [] }, my_turn: true, ...over.card },
  request: { id: 'r1', type: 'inquiry', status: 'awaiting_review', child_name: '가온', risk_level: 'normal', classroom_id: 'cls-1', created_at: '2026-12-30T09:00:00+09:00' },
  evidence: over.evidence ?? [
    { source_kind: 'document', chunk_id: 101, parent_visible: true, document_title: '운영 규정', location: '1쪽', effective_from: '2026-09-01', quote: '안내', is_current: true },
    { source_kind: 'document', chunk_id: 102, parent_visible: true, document_title: '원아 수첩', location: '2쪽', effective_from: '2026-09-01', quote: '수첩', is_current: true },
  ],
  warnings: [], messages: [], parent_choices: [], director_instruction: null, timeline: [],
});

const cardDetailPayload = (over = {}) => ({
  id: 'card-1', version: 1, kind: 'reply_draft', requestId: 'req-1', type: 'inquiry', status: 'awaiting_review', risk: 'normal',
  title: '문의', childName: '가온', guardianName: '가온 보호자', requesterName: '가온 보호자', className: '별빛반',
  createdAt: '2026-12-30T09:00:00+09:00', original: '문의 원문', summary: '문의', draft: '처음 AI 초안',
  sources: [
    { doc: '운영 규정', where: '1쪽', effective: '2026-09-01', old: false, chunkId: 101, parentVisible: true },
    { doc: '원아 수첩', where: '2쪽', effective: '2026-09-01', old: false, chunkId: 102, parentVisible: true },
  ],
  messages: [], warnings: [], noEvidence: false, afterBooking: false, cancelled: false, hasDispatch: false, riskReleased: false,
  assigned: true, assignee: { id: 'teacher-1', name: '담임', role: 'teacher' }, history: [], closed: false,
  ...over,
});

beforeEach(() => {
  globalThis.localStorage = makeStorage();
  globalThis.window = { clearTimeout: () => {}, setTimeout: (fn) => { globalThis.__lastTimer = fn; return 1; } };
  globalThis.__evPosted = [];
  globalThis.__evActions = [];
});

afterEach(() => {
  unmount();
  delete globalThis.localStorage;
  delete globalThis.window;
  delete globalThis.__evThreadDetail;
  delete globalThis.__evCard;
  delete globalThis.__evPosted;
  delete globalThis.__evActions;
  delete globalThis.__lastTimer;
});

test('[TEST] 7번: ThreadV2는 휴대폰 입력창에서 근거 칩을 details로 접어 두고 "함께 보낼 근거 N개"만 먼저 보여 준다', () => {
  globalThis.__evThreadDetail = threadPayload();
  mount();
  const all = renderView(ThreadV2, {}, { entry: '/teacher/inbox/c1', path: '/teacher/inbox/:cardId' });
  const evDetails = all.find((n) => n.type === 'details' && text(n).includes('함께 보낼 근거 2개'));
  assert.ok(evDetails, '함께 보낼 근거 2개 details가 있어야 해요');
  assert.equal(Boolean(evDetails.props.open), false, '기본은 접혀 있어야 해요');
  const summary = all.find((n) => n.type === 'summary' && text(n).includes('함께 보낼 근거 2개'));
  assert.ok(summary, 'summary에 함께 보낼 근거 N개가 보여야 해요');
});

test('[TEST] 2번: ThreadV2에서 근거를 빼거나 초안을 비운 뒤 나갔다 와도 뺀 근거가 되살아나지 않는다', async () => {
  globalThis.__evThreadDetail = threadPayload();
  mount();
  let all = renderView(ThreadV2, {}, { entry: '/teacher/inbox/c1', path: '/teacher/inbox/:cardId' });
  // 근거 칩 101을 빼고 나간다
  const chip101 = all.find((n) => n.type === 'button' && text(n).includes('운영 규정'));
  assert.ok(chip101);
  chip101.props.onClick();
  all = renderView(ThreadV2, {}, { entry: '/teacher/inbox/c1', path: '/teacher/inbox/:cardId' });
  assert.ok(all.some((n) => n.type === 'summary' && text(n).includes('함께 보낼 근거 1개')));
  unmount();

  // 다시 돌아왔을 때도 101은 빠진 상태여야 한다
  mount();
  all = renderView(ThreadV2, {}, { entry: '/teacher/inbox/c1', path: '/teacher/inbox/:cardId' });
  assert.ok(all.some((n) => n.type === 'summary' && text(n).includes('함께 보낼 근거 1개')));
  const sendBtn = all.find((n) => n.type === 'button' && text(n) === '보내기');
  await sendBtn.props.onClick();
  assert.deepEqual(globalThis.__evPosted.at(-1).body.edited_content.evidence_chunk_ids, [102]);
  unmount();

  // 초안을 비워 전체 근거를 뺀 뒤, 나간 사이 새 초안(chunk 203)이 와도 새 근거가 자동 부착되지 않아야 한다
  globalThis.__evThreadDetail = threadPayload();
  mount();
  all = renderView(ThreadV2, {}, { entry: '/teacher/inbox/c1', path: '/teacher/inbox/:cardId' });
  const ta = all.find((n) => n.type === 'textarea' && n.props['aria-label'] === '답장 내용');
  ta.props.onChange({ target: { value: '', style: {}, scrollHeight: 40 } });
  all = renderView(ThreadV2, {}, { entry: '/teacher/inbox/c1', path: '/teacher/inbox/:cardId' });
  all.find((n) => n.type === 'textarea').props.onChange({ target: { value: '직접 새로 쓴 답장', style: {}, scrollHeight: 40 } });
  unmount();

  globalThis.__evThreadDetail = threadPayload({
    card: { version: 2, draft: { text: '새 AI 초안 v2' } },
    evidence: [{ source_kind: 'document', chunk_id: 203, parent_visible: true, document_title: '새 안내문', location: '1쪽', effective_from: '2026-09-01', quote: '새', is_current: true }],
  });
  mount();
  all = renderView(ThreadV2, {}, { entry: '/teacher/inbox/c1', path: '/teacher/inbox/:cardId' });
  assert.ok(all.some((n) => n.type === 'summary' && text(n).includes('함께 보낼 근거 0개')));
  await all.find((n) => n.type === 'button' && text(n) === '보내기').props.onClick();
  assert.deepEqual(globalThis.__evPosted.at(-1).body.edited_content.evidence_chunk_ids, []);
});

test('[TEST] 2번: CardDetail에서 뺀 근거가 나갔다 와도 유지되고, 새 초안 도착 시에도 되살아나지 않는다', () => {
  globalThis.__evCard = cardDetailPayload();
  mount();
  let all = renderView(CardDetail, { id: 'card-1', role: 'teacher', backTo: '/inbox' });
  // 보내기 시트 열기 -> 근거 101 제외
  all.find((n) => n.type === 'button' && text(n).includes('승인하고 보내기')).props.onClick();
  all = renderView(CardDetail, { id: 'card-1', role: 'teacher', backTo: '/inbox' });
  const chip101 = all.find((n) => n.type === 'button' && text(n).includes('운영 규정'));
  assert.ok(chip101);
  chip101.props.onClick();
  unmount();

  // 다시 열었을 때도 101이 제외돼 있어야 한다
  mount();
  all = renderView(CardDetail, { id: 'card-1', role: 'teacher', backTo: '/inbox' });
  all.find((n) => n.type === 'button' && text(n).includes('승인하고 보내기')).props.onClick();
  all = renderView(CardDetail, { id: 'card-1', role: 'teacher', backTo: '/inbox' });
  const chip101Again = all.find((n) => n.type === 'button' && text(n).includes('운영 규정'));
  assert.equal(chip101Again.props['aria-pressed'], false, '나갔다 와도 뺀 근거가 유지돼야 해요');

  // 보내기 클릭 시 evidenceChunkIds=[102] 전달
  all.find((n) => n.type === 'button' && text(n) === '보내기').props.onClick();
  globalThis.__lastTimer();
  assert.deepEqual(globalThis.__evActions.at(-1).evidenceChunkIds, [102]);
  unmount();

  // 초안을 비워 전체 근거를 뺀 뒤 나간 사이 v2(chunk 203)가 와도 새 근거가 자동으로 붙지 않아야 한다
  globalThis.__evCard = cardDetailPayload();
  mount();
  all = renderView(CardDetail, { id: 'card-1', role: 'teacher', backTo: '/inbox' });
  const ta = all.find((n) => n.type === 'textarea');
  ta.props.onChange({ target: { value: '' } });
  all = renderView(CardDetail, { id: 'card-1', role: 'teacher', backTo: '/inbox' });
  all.find((n) => n.type === 'textarea').props.onChange({ target: { value: '직접 쓴 답장' } });
  unmount();

  globalThis.__evCard = cardDetailPayload({
    version: 2,
    draft: '새 AI 초안 v2',
    sources: [{ doc: '새 규정', where: '1쪽', effective: '2026-09-01', old: false, chunkId: 203, parentVisible: true }],
  });
  mount();
  all = renderView(CardDetail, { id: 'card-1', role: 'teacher', backTo: '/inbox' });
  all.find((n) => n.type === 'button' && text(n).includes('승인하고 보내기')).props.onClick();
  all = renderView(CardDetail, { id: 'card-1', role: 'teacher', backTo: '/inbox' });
  const chip203 = all.find((n) => n.type === 'button' && text(n).includes('새 규정'));
  assert.equal(chip203.props['aria-pressed'], false, '새 초안이 와도 전체 제거 상태가 유지돼야 해요');
});
