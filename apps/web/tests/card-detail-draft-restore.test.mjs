import assert from 'node:assert/strict';
import test, { afterEach, beforeEach } from 'node:test';
import { fixture } from './render.mjs';

const { CardDetail, renderTree, flushEffects } = await fixture(`
  export { CardDetail } from '@/features/inbox/CardDetail';
  import { renderToStaticMarkup } from 'react-dom/server';
  import { MemoryRouter } from 'react-router';
  export function renderTree(view, props = {}) {
    let tree;
    const Capture = () => {
      const h = globalThis.__cdHooks;
      h.si = 0; h.ri = 0; h.ei = 0;
      tree = view(props);
      return null;
    };
    renderToStaticMarkup(<MemoryRouter><Capture /></MemoryRouter>);
    return tree;
  }
  export function flushEffects() {
    const h = globalThis.__cdHooks;
    const pending = h.pending.splice(0);
    for (const run of pending) run();
  }
`, {
  react: `
    export * from 'react';
    const depsEqual = (a, b) => a && b && a.length === b.length && a.every((v, i) => Object.is(v, b[i]));
    export const useState = (first) => {
      const h = globalThis.__cdHooks;
      const i = h.si++;
      if (!(i in h.states)) h.states[i] = typeof first === 'function' ? first() : first;
      return [h.states[i], (v) => { h.states[i] = typeof v === 'function' ? v(h.states[i]) : v; }];
    };
    export const useRef = (current) => {
      const h = globalThis.__cdHooks;
      const i = h.ri++;
      if (!(i in h.refs)) h.refs[i] = { current };
      return h.refs[i];
    };
    export const useCallback = (fn) => fn;
    export const useEffect = (fn, deps) => {
      const h = globalThis.__cdHooks;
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
    export const api = () => globalThis.__cdDetail;
    export const uuid = () => 'fixture-key';
    export const getToken = () => '';
    export const refreshSession = () => Promise.resolve();
  `,
  '@/api/cards': `
    export const useCard = () => ({ data: globalThis.__cdCard, isLoading: false, isFetching: false, isError: false, refetch: () => {} });
    export const useAllCards = () => [];
    export const useCardAction = () => ({ mutate: () => {}, isPending: false });
    export const newKey = () => 'fixture-key';
    export const directorSpoke = () => undefined;
  `,
  '@/api/stream': `export const useLiveStream = () => ({ data: null, isFetching: false });`,
  '@/app/session': `export const useSession = () => ({ user: { id: 'director-1', role: 'director' } });`,
  '@/api/reviews': `
    export const useMyConsultation = () => ({ data: null, isFetching: false, isError: false, isSuccess: true });
    export const useReviewList = () => ({ data: [], isFetching: false, isError: false, isSuccess: true });
  `,
  '@/api/memory': `export const REASON_LABEL = {}; export const useRuleDecision = () => ({ mutate: () => {}, isPending: false });`,
  '@/components/Button': `export const Button = ({ children, onClick, disabled, ...props }) => <button onClick={onClick} disabled={disabled} {...props}>{children}</button>;`,
  '@/components/Icon': `export const Icon = () => null;`,
  '@/components/Sheet': `export const Sheet = () => null;`,
  '@/components/StateView': `export const SkeletonRows = () => null; export const StateView = () => null;`,
  '@/components/Tags': `export const Pill = () => null; export const StatusPill = () => null; export const TypeTag = () => null;`,
  '@/components/Toast': `export const useToast = () => () => {};`,
  '@/components/AiNote': `export const CheckLine = () => null;`,
  '@/features/inbox/ConsultDelay': `export const ConsultDelay = () => null;`,
  '@/features/inbox/Reassign': `export const Reassign = () => null;`,
  '@/features/inbox/InboxPage': `export const BackLink = () => null;`,
});

const nodes = (n) => {
  if (!n || typeof n !== 'object') return [];
  if (Array.isArray(n)) return n.flatMap(nodes);
  // 닫힌 Sheet 내부 JSX props.children은 실제 화면에 안 그려지므로 제외한다
  if (n.type?.name === 'Sheet' && !n.props?.open) return [];
  return [n, ...nodes(n.props?.children)];
};
const isReplyTextarea = (n) => n.type === 'textarea' && typeof n.props?.['aria-label'] === 'string' && n.props['aria-label'].includes('초안 고치기');
const text = (n) => (n == null || typeof n === 'boolean' ? '' : typeof n !== 'object' ? String(n) : Array.isArray(n) ? n.map(text).join('') : text(n.props?.children));

const makeStorage = () => {
  const map = new Map();
  return {
    getItem: (k) => (map.has(k) ? map.get(k) : null),
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: (k) => map.delete(k),
  };
};

const makeCard = (overrides = {}) => ({
  id: 'card-1',
  version: 1,
  kind: 'reply_draft',
  requestId: 'req-1',
  type: 'complaint',
  status: 'awaiting_review',
  risk: 'normal',
  title: '환불 요청',
  childName: '하늘',
  guardianName: '하늘이 보호자',
  requesterName: '하늘이 보호자',
  className: '별빛반',
  createdAt: '2026-12-30T09:00:00+09:00',
  original: '원비를 환불해 주세요.',
  summary: '환불 요청',
  draft: '처음 AI 초안',
  sources: [],
  messages: [],
  warnings: [],
  noEvidence: false,
  afterBooking: false,
  cancelled: false,
  hasDispatch: false,
  riskReleased: false,
  assigned: true,
  assignee: { id: 'director-1', name: '원장님', role: 'director' },
  history: [],
  closed: false,
  ...overrides,
});

const mount = () => {
  globalThis.__cdHooks = { si: 0, ri: 0, ei: 0, states: [], refs: [], effects: [], pending: [] };
};

const renderAndFlush = (props = { id: 'card-1', role: 'director', backTo: '/director/inbox' }) => {
  let tree = renderTree(CardDetail, props);
  flushEffects();
  tree = renderTree(CardDetail, props);
  flushEffects();
  return nodes(tree);
};

const unmount = () => {
  for (const e of globalThis.__cdHooks?.effects ?? []) {
    if (typeof e?.cleanup === 'function') e.cleanup();
  }
  globalThis.__cdHooks = null;
};

beforeEach(() => {
  globalThis.localStorage = makeStorage();
  globalThis.window = { clearTimeout: () => {}, setTimeout: () => 0 };
});

afterEach(() => {
  unmount();
  delete globalThis.localStorage;
  delete globalThis.window;
  delete globalThis.__cdCard;
});

test('[TEST] 원장 답장을 고치다 나간 사이 새 AI 초안이 오면 쓰던 글을 두고 새 초안으로 바꾸기를 보여 줘요', () => {
  // 1) 처음 AI 초안으로 마운트 후 수정
  globalThis.__cdCard = makeCard({ draft: '처음 AI 초안' });
  mount();
  let all = renderAndFlush();
  const textarea1 = all.find(isReplyTextarea);
  assert.ok(textarea1, '원장 본인 담당 답장 칸이 있어야 해요');
  assert.equal(textarea1.props.value, '처음 AI 초안');
  textarea1.props.onChange({ target: { value: '[TEST] 원장이 고치던 답장' } });
  unmount();

  // 2) 나간 사이 AI 초안이 새로 도착한 뒤 다시 열기
  globalThis.__cdCard = makeCard({ draft: '새로 온 AI 초안', version: 2 });
  mount();
  all = renderAndFlush();
  const textarea2 = all.find(isReplyTextarea);
  assert.ok(textarea2);
  assert.equal(textarea2.props.value, '[TEST] 원장이 고치던 답장');
  const replaceBtn = all.find((n) => n.type === 'button' && text(n) === '새 초안으로 바꾸기');
  assert.ok(replaceBtn, '새 초안으로 바꾸기 버튼이 보여야 해요');

  // 3) 새 초안으로 바꾸기 클릭 -> 새 초안 반영, 버튼 사라짐, 임시 저장 삭제
  replaceBtn.props.onClick();
  all = renderAndFlush();
  assert.equal(all.find(isReplyTextarea).props.value, '새로 온 AI 초안');
  assert.equal(all.find((n) => n.type === 'button' && text(n) === '새 초안으로 바꾸기'), undefined);
  assert.equal(localStorage.getItem('yuchion.cardDraft.card-1'), null);
  unmount();

  // 4) 나갔다 다시 와도 새 초안 그대로이고 버튼이 다시 뜨지 않아요
  mount();
  all = renderAndFlush();
  assert.equal(all.find(isReplyTextarea).props.value, '새로 온 AI 초안');
  assert.equal(all.find((n) => n.type === 'button' && text(n) === '새 초안으로 바꾸기'), undefined);
});

test('[TEST] 원장 답장을 고치다 나갔는데 AI 초안이 안 바뀌었으면 바꾸기 안내 없이 쓰던 글을 되살려요', () => {
  globalThis.__cdCard = makeCard({ draft: '처음 AI 초안' });
  mount();
  let all = renderAndFlush();
  all.find(isReplyTextarea).props.onChange({ target: { value: '[TEST] 그대로 남은 답장' } });
  unmount();

  // AI 초안이 그대로인 채 재마운트
  globalThis.__cdCard = makeCard({ draft: '처음 AI 초안' });
  mount();
  all = renderAndFlush();
  assert.equal(all.find(isReplyTextarea).props.value, '[TEST] 그대로 남은 답장');
  assert.equal(all.find((n) => n.type === 'button' && text(n) === '새 초안으로 바꾸기'), undefined);
});

test('[TEST] 이미 보낸 뒤에는 쓰던 글 복원이나 새 초안으로 바꾸기가 뜨지 않아요', () => {
  // (a) 이미 보낸 카드, localStorage 비어 있음
  globalThis.__cdCard = makeCard({ status: 'sent_or_booked', closed: true, draft: '이미 보낸 답장' });
  mount();
  let all = renderAndFlush();
  assert.equal(all.find(isReplyTextarea), undefined);
  assert.equal(all.find((n) => n.type === 'button' && text(n) === '새 초안으로 바꾸기'), undefined);
  assert.ok(all.some((n) => n.type === 'p' && text(n) === '이미 보낸 답장'));
  unmount();

  // (b) localStorage에 예전 쓰던 글이 남은 채 다른 곳에서 이미 보내진 민원 카드
  localStorage.setItem('yuchion.cardDraft.card-1', JSON.stringify({ base: '처음 AI 초안', text: '예전 쓰던 글' }));
  globalThis.__cdCard = makeCard({ type: 'complaint', status: 'sent_or_booked', closed: true, draft: '이미 보낸 답장' });
  mount();
  all = renderAndFlush();
  assert.equal(all.find(isReplyTextarea), undefined);
  assert.equal(all.find((n) => n.type === 'button' && text(n) === '새 초안으로 바꾸기'), undefined);
  assert.ok(all.some((n) => n.type === 'p' && text(n) === '이미 보낸 답장'));
});
