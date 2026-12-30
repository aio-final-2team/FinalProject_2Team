import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const evalInterval = (ri, data) => (typeof ri === 'function' ? ri({ state: { data } }) : ri);

/* ── 1. Smart polling & mount/focus refresh (data.ts + NoteV2.tsx) ── */
async function loadDataModule() {
  return fixture(`
    export { useChild, useNotesOn } from '@/v2/parent/data';
  `, {
    react: `
      const hooks = { effects: [], sub: null };
      globalThis.__reactHooks = hooks;
      export const useEffect = (fn, deps) => { hooks.effects.push({ fn, deps }); };
      export const useSyncExternalStore = (subscribe, getSnapshot) => {
        hooks.sub = subscribe;
        return getSnapshot();
      };
    `,
    '@tanstack/react-query': `
      export const useQuery = (opts) => {
        globalThis.__capturedQueries.push(opts);
        const key = opts.queryKey?.[0];
        if (key === 'me') return globalThis.__meResult;
        if (key === 'parent-notes') return globalThis.__notesResult;
        return {};
      };
      export const useQueries = () => [];
    `,
    '@/api/client': `export const api = async () => ({});`,
    '@/api/requests': `export const useMyRequests = () => ({}); export const useRequest = () => ({});`,
    '@/api/staff': `export const kstDate = (n = 0) => n === 0 ? '2026-12-30' : '2026-12-29'; export const kstDay = (s) => String(s).slice(0, 10);`,
    '@/api/bus': `export const busPollInterval = () => false; export const childBus = async () => ({ running: false, stops: [] });`,
    '@/config/features': `export const SHOW_OPTIONAL_FEATURES = false;`,
    '@/assets/brand/motion/buddy-ring.svg?url': `export default 'buddy.svg';`,
  });
}

function setupSessionStorage() {
  const store = new Map();
  globalThis.sessionStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(k, String(v)); },
    removeItem: (k) => { store.delete(k); },
    clear: () => { store.clear(); },
  };
  return store;
}

test('[TEST] 홈(useChild) 알림장 폴링은 오늘 안 온 아이가 있을 때만 15초로 돌고, 다 오면 멈춘다', async () => {
  setupSessionStorage();
  const { useChild } = await loadDataModule();

  // Single child
  globalThis.__capturedQueries = [];
  globalThis.__meResult = { data: { user: { display_name: '보호자' }, children: [{ id: 'c1', display_name: '하늘', classroom_id: 'r1' }] } };
  globalThis.__notesResult = { data: [], isPending: false };
  useChild(true);
  const singleOpts = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'parent-notes');
  assert.ok(singleOpts, 'parent-notes query must exist');
  assert.equal(evalInterval(singleOpts.refetchInterval, []), 15_000, '아직 안 온 아이가 있으면 15초');
  assert.equal(evalInterval(singleOpts.refetchInterval, [{ child_id: 'c1' }]), false, '외동 알림장 도착 시 멈춤');
  assert.equal(singleOpts.refetchOnMount, 'always', '재진입 시 정정 반영을 위해 always');
  assert.equal(singleOpts.refetchOnWindowFocus, 'always', '앱 복귀 시 정정 반영을 위해 always');

  // Two children
  globalThis.__capturedQueries = [];
  globalThis.__meResult = {
    data: {
      user: { display_name: '보호자' },
      children: [
        { id: 'bada', display_name: '바다', classroom_id: 'r1' },
        { id: 'noel', display_name: '노을', classroom_id: 'r2' },
      ],
    },
  };
  globalThis.__notesResult = { data: [], isPending: false };
  useChild(true);
  const twoOpts = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'parent-notes');
  assert.equal(evalInterval(twoOpts.refetchInterval, []), 15_000, '둘 다 없으면 15초');
  assert.equal(evalInterval(twoOpts.refetchInterval, [{ child_id: 'noel' }]), 15_000, '한 아이만 왔으면 15초');
  assert.equal(evalInterval(twoOpts.refetchInterval, [{ child_id: 'bada' }, { child_id: 'noel' }]), false, '둘 다 왔으면 멈춤');
});

test('[TEST] 알림장 상세(NoteV2)는 오늘만 대기 중 15초 폴링하고 지난 날은 폴링하지 않는다', async () => {
  setupSessionStorage();
  const dataMod = await loadDataModule();
  globalThis.__realUseNotesOn = dataMod.useNotesOn;
  const { render } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import NoteV2 from '@/v2/parent/NoteV2';
    export const render = () => renderToStaticMarkup(<NoteV2 />);
  `, {
    'react-router': `export const Link = ({ children }) => <a>{children}</a>; export const useParams = () => ({ date: globalThis.__noteDate });`,
    '@/api/notes': `export const useSuppliesCheck = () => ({ isPending: false, isError: false, mutate: () => {}, reset: () => {} });`,
    '@/api/meals': `export const useMeals = () => ({});`,
    '@/api/staff': `export const kstDate = (n = 0) => n === 0 ? '2026-12-30' : '2026-12-29'; export const kstDay = (s) => String(s).slice(0, 10);`,
    '@/v2/parent/data': `
      export const hm = (x) => x;
      export const md = (x) => x;
      export const useChild = () => ({ child: { id: 'c1', display_name: '하늘' }, kids: [{ id: 'c1', display_name: '하늘' }, { id: 'c2', display_name: '노을' }] });
      export const useNotesOn = (...args) => globalThis.__realUseNotesOn(...args);
      export const useMealPhoto = () => ({});
    `,
    '@/v2/parent/KidPick': `export const KidPick = () => null;`,
    '@/v2/parent/ParentV2Layout': `export const BackTop = () => null; export const useBackTo = (x) => x;`,
    '@/components/AuthPhoto': `export const AuthPhoto = () => null;`,
    '@/v2/parent/PhotoZoom': `export default () => null;`,
    '@/v2/parent/BState': `export const BState = ({ children }) => <div>{children}</div>;`,
  });

  // Today
  globalThis.__noteDate = '2026-12-30';
  globalThis.__capturedQueries = [];
  globalThis.__notesResult = { data: [], isPending: false, isError: false };
  render();
  const todayOpts = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'parent-notes');
  assert.ok(todayOpts);
  assert.equal(evalInterval(todayOpts.refetchInterval, []), 15_000);
  assert.equal(evalInterval(todayOpts.refetchInterval, [{ child_id: 'c1' }]), 15_000);
  assert.equal(evalInterval(todayOpts.refetchInterval, [{ child_id: 'c1' }, { child_id: 'c2' }]), false);
  assert.equal(todayOpts.refetchOnMount, 'always');
  assert.equal(todayOpts.refetchOnWindowFocus, 'always');

  // Past date
  globalThis.__noteDate = '2026-12-20';
  globalThis.__capturedQueries = [];
  globalThis.__notesResult = { data: [], isPending: false, isError: false };
  render();
  const pastOpts = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'parent-notes');
  assert.ok(pastOpts);
  assert.equal(evalInterval(pastOpts.refetchInterval, []), false, '지난 날 알림장은 폴링하지 않아야 함');
  assert.equal(pastOpts.refetchOnMount, 'always');
  assert.equal(pastOpts.refetchOnWindowFocus, 'always');
});

/* ── 2. Error must NOT overwrite existing data (HomeV2 & NoteV2) ── */
test('[TEST] 홈(HomeV2)은 이미 받은 데이터가 있으면 재조회 실패(isError)에도 화면을 덮지 않는다', async () => {
  const { render } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import HomeV2 from '@/v2/parent/HomeV2';
    export const render = () => renderToStaticMarkup(<HomeV2 />);
  `, {
    '@tanstack/react-query': `export const useInfiniteQuery = () => ({ data: undefined, isPending: false, isError: false, isFetching: false, hasNextPage: false, fetchNextPage: () => {}, refetch: () => {} }); export const useQueryClient = () => ({ setQueryData: () => {} });`,
    'react-router': `export const Link = ({ children, ...p }) => <a {...p}>{children}</a>;`,
    '@/api/client': `export const api = async () => ({});`,
    '@/api/notifications': `export const useNotifications = () => ({ data: { items: [] } });`,
    '@/api/classPhotos': `export const useFamilyClassPhotos = () => ({ data: undefined });`,
    '@/api/staff': `export const kstDate = () => '2026-12-30';`,
    '@/components/AuthPhoto': `export const AuthPhoto = () => null;`,
    '@/components/Brand': `export const Buddy = () => null; export const MainLogo = () => null;`,
    '@/v2/parent/ParentV2Layout': `export const Ic = { bell: null, video: null, chev: null };`,
    '@/v2/parent/Todo': `export const TodayTodo = ({ note }) => <div>{note}</div>; export const useKidPrefix = () => () => '';`,
    '@/v2/parent/data': `
      export const hm = () => '15:00';
      export const noteItem = (n, k) => n.content.items.find((i) => i.key === k)?.value || '';
      export const useBus = () => ({ data: undefined });
      export const useChild = () => globalThis.__homeChild;
      export const useTodayBooking = () => null;
      export const useTodayRequests = () => ({ reqs: { isPending: false, failureCount: 0 }, consult: undefined });
    `,
    '@/v2/parent/BState': `export const BState = ({ children }) => <section data-bstate="1">{children}</section>;`,
    '@/v2/parent/KidPick': `export const KidPick = () => null;`,
    '@/v2/parent/teacherPhotos': `export const teacherPhotosOn = () => [];`,
    '@/v2/parent/BusLine': `export const BusCard = () => null;`,
  });

  const sampleNote = {
    id: 'n1',
    child_id: 'c1',
    note_date: '2026-12-30',
    sent_at: '2026-12-30T06:00:00Z',
    content: { items: [{ key: 'child', label: '아이의 하루', value: '[TEST] 유지될 알림장 본문', source: { type: 'teacher_input' } }] },
  };
  const meOk = { isPending: false, isError: false, data: { user: { display_name: '보호자' }, children: [{ id: 'c1', display_name: '하늘' }] }, refetch: () => {} };

  // Note already arrived + refetch error
  globalThis.__homeChild = { me: meOk, today: { isPending: false, isError: true, data: [sampleNote], refetch: () => {} }, child: { id: 'c1', display_name: '하늘' }, note: sampleNote };
  const htmlWithNote = render();
  assert.match(htmlWithNote, /유지될 알림장 본문/);
  assert.doesNotMatch(htmlWithNote, /오늘 소식을 불러오지 못했어요/);

  // Empty array already received + refetch error
  globalThis.__homeChild = { me: meOk, today: { isPending: false, isError: true, data: [], refetch: () => {} }, child: { id: 'c1', display_name: '하늘' }, note: undefined };
  const htmlEmpty = render();
  assert.match(htmlEmpty, /아직 도착하지 않았어요/);
  assert.doesNotMatch(htmlEmpty, /오늘 소식을 불러오지 못했어요/);

  // No data yet + initial error -> show error screen
  globalThis.__homeChild = { me: meOk, today: { isPending: false, isError: true, data: undefined, refetch: () => {} }, child: { id: 'c1', display_name: '하늘' }, note: undefined };
  const htmlFirstFail = render();
  assert.match(htmlFirstFail, /오늘 소식을 불러오지 못했어요/);
});

test('[TEST] 알림장 상세(NoteV2)는 이미 받은 데이터가 있으면 재조회 실패(isError)에도 화면을 덮지 않는다', async () => {
  const { render } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import NoteV2 from '@/v2/parent/NoteV2';
    export const render = () => renderToStaticMarkup(<NoteV2 />);
  `, {
    'react-router': `export const Link = ({ children }) => <a>{children}</a>; export const useParams = () => ({ date: '2026-12-30' });`,
    '@/api/notes': `export const useSuppliesCheck = () => ({ isPending: false, isError: false, mutate: () => {}, reset: () => {} });`,
    '@/api/meals': `export const useMeals = () => ({});`,
    '@/api/staff': `export const kstDate = () => '2026-12-30'; export const kstDay = (s) => String(s).slice(0, 10);`,
    '@/v2/parent/data': `
      export const hm = () => '15:00';
      export const md = (d) => d;
      export const useChild = () => ({ child: { id: 'c1', display_name: '하늘' }, kids: [{ id: 'c1', display_name: '하늘' }] });
      export const useNotesOn = () => globalThis.__detailNotes;
      export const useMealPhoto = () => ({});
    `,
    '@/v2/parent/KidPick': `export const KidPick = () => null;`,
    '@/v2/parent/ParentV2Layout': `export const BackTop = () => null; export const useBackTo = (x) => x;`,
    '@/components/AuthPhoto': `export const AuthPhoto = () => null;`,
    '@/v2/parent/PhotoZoom': `export default () => null;`,
    '@/v2/parent/BState': `export const BState = ({ children }) => <section data-bstate="1">{children}</section>;`,
  });

  const sampleNote = {
    id: 'n1',
    child_id: 'c1',
    note_date: '2026-12-30',
    sent_at: '2026-12-30T06:00:00Z',
    content: { items: [{ key: 'child', label: '아이의 하루', value: '[TEST] 상세 화면 유지 글', source: { type: 'teacher_input' } }] },
  };

  globalThis.__detailNotes = { isPending: false, isError: true, data: [sampleNote], refetch: () => {} };
  const htmlKept = render();
  assert.match(htmlKept, /상세 화면 유지 글/);
  assert.doesNotMatch(htmlKept, /알림장을 불러오지 못했어요/);

  globalThis.__detailNotes = { isPending: false, isError: true, data: undefined, refetch: () => {} };
  const htmlFail = render();
  assert.match(htmlFail, /알림장을 불러오지 못했어요/);
});

/* ── 3. Child stays locked once shown, initial load still picks child with note ── */
test('[TEST] 다자녀 보호자가 아이를 고르지 않아도 한 번 보여 준 아이는 새로 읽어도 바뀌지 않는다', async () => {
  const { useChild } = await loadDataModule();
  const kids = [
    { id: 'bada', display_name: '바다', classroom_id: 'r1' },
    { id: 'noel', display_name: '노을', classroom_id: 'r2' },
  ];
  const flushEffects = () => {
    const fns = globalThis.__reactHooks.effects.splice(0);
    for (const e of fns) e.fn();
  };

  // Case A: Initially neither child has a note -> shows 바다 -> later 노을 gets note first -> stays on 바다
  setupSessionStorage();
  globalThis.__capturedQueries = [];
  globalThis.__meResult = { data: { user: { display_name: '보호자' }, children: kids } };
  globalThis.__notesResult = { data: [], isPending: false };
  const firstA = useChild(true);
  assert.equal(firstA.child?.id, 'bada');
  flushEffects();

  globalThis.__notesResult = { data: [{ id: 'n2', child_id: 'noel', note_date: '2026-12-30', sent_at: '2026-12-30T06:00:00Z' }], isPending: false };
  const afterA = useChild(true);
  assert.equal(afterA.child?.id, 'bada', '둘째 알림장이 먼저 와도 보던 첫째가 바뀌면 안 됨');

  // Case B: While today.data is undefined (loading), must NOT lock first child early; once 노을's note loads, picks 노을 and locks it
  setupSessionStorage();
  globalThis.__capturedQueries = [];
  globalThis.__notesResult = { data: undefined, isPending: true };
  useChild(true);
  flushEffects();

  globalThis.__notesResult = { data: [{ id: 'n2', child_id: 'noel', note_date: '2026-12-30', sent_at: '2026-12-30T06:00:00Z' }], isPending: false };
  const firstB = useChild(true);
  assert.equal(firstB.child?.id, 'noel', '처음 진입 시 오늘 알림장이 온 아이를 먼저 보여 줘야 함');
  flushEffects();

  globalThis.__notesResult = {
    data: [
      { id: 'n1', child_id: 'bada', note_date: '2026-12-30', sent_at: '2026-12-30T06:01:00Z' },
      { id: 'n2', child_id: 'noel', note_date: '2026-12-30', sent_at: '2026-12-30T06:00:00Z' },
    ],
    isPending: false,
  };
  const afterB = useChild(true);
  assert.equal(afterB.child?.id, 'noel', '둘째가 먼저 보여진 뒤 첫째가 와도 유지돼야 함');
});

/* ── 4. ReviewSheet links use replace ── */
test('[TEST] ReviewSheet 안 이동 링크는 모두 replace를 써서 뒤로 가기 한 번에 홈으로 돌아간다', async () => {
  const { render } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import ReviewSheet from '@/v2/live/ReviewsV2';
    export const render = (props) => renderToStaticMarkup(<ReviewSheet {...props} onClose={() => {}} />);
  `, {
    'react-router': `
      export const Link = ({ to, replace, children, ...p }) => <a href={to} data-replace={String(!!replace)} {...p}>{children}</a>;
      export const Navigate = () => null;
      export const useLocation = () => ({ state: null });
      export const useParams = () => ({});
    `,
    '@tanstack/react-query': `export const useQueryClient = () => ({ invalidateQueries: () => {} });`,
    '@/api/client': `export class ApiError extends Error {};`,
    '@/api/reviews': `
      export const useCardsOf = () => ({ data: new Map() });
      export const useReviewList = () => ({ data: [] });
      export const useStaffReviews = () => ({ list: { data: globalThis.__reviews, isPending: false, isError: false, isFetching: false }, decide: { isPending: false, isSuccess: false, mutate: () => {} } });
    `,
    '@/features/reviews/ReviewsPage': `
      export const eventConflictLines = () => [];
      export const holdMessages = () => [];
      export const original = () => ({ to: '/teacher/photos', label: '활동 사진' });
      export const reasonText = () => '사진 공개 동의 확인';
    `,
    '@/features/notes/MissingFields': `export const MissingHint = () => null;`,
    '@/v2/live/Icons': `export const Chev = () => null;`,
    '@/v2/live/OnState': `export const LoadFail = () => null;`,
    '@/components/useSheetBack': `export const useSheetBack = () => {};`,
    '@/v2/live/Preparation': `export const Preparation = () => null;`,
    '@/v2/live/cardState': `export const reviewActions = (r) => r.allowed_actions; export const togetherLine = () => '';`,
    '@/v2/live/useSheetDrag': `export const useSheetDrag = () => ({ grab: null, close: async () => {} });`,
  });

  globalThis.__reviews = [{
    id: 'rev1',
    version: 1,
    kind: 'needs_info',
    child_name: null,
    request_preview: '사진 1 — 흐림',
    reason_note: '사진 1 — 흐림',
    hold_codes: ['H4'],
    allowed_actions: ['confirm'],
    target: { work_type: 'photo', source_kind: 'photo', source_id: 's1' },
  }];

  const detailHtml = render({ ids: ['rev1'] });
  const goMatch = detailHtml.match(/<a[^>]*href="\/teacher\/photos"[^>]*>/);
  assert.ok(goMatch, '활동 사진 링크가 있어야 함');
  assert.match(goMatch[0], /data-replace="true"/, '상세 시트의 업무 링크에 replace가 있어야 함');

  const alsoHtml = render({ ids: ['rev1'], also: { place: '알림장', line: '오늘 알림장 확인', to: '/teacher/notes/check' } });
  const alsoMatch = alsoHtml.match(/<a[^>]*href="\/teacher\/notes\/check"[^>]*>/);
  assert.ok(alsoMatch, 'also 링크가 있어야 함');
  assert.match(alsoMatch[0], /data-replace="true"/, 'also 링크에도 replace가 있어야 함');
});

/* ── 5. Unified child note ordering across NoteCheckV2, SendPreview, SentList ── */
test('[TEST] 확인·미리보기·보낸 뒤 세 화면의 아이별 알림장 순서가 같다', async () => {
  const kids = [
    { id: 'gaon', display_name: '가온' },
    { id: 'narae', display_name: '나래' },
    { id: 'daon', display_name: '다온' },
  ];
  const dayLine = { key: 'day', label: '오늘 활동', value: '블록 놀이', source: { type: 'teacher_input' } };
  const makeNotes = (daonReply = false) => [
    {
      id: 'n-daon', child_id: 'daon', note_date: '2026-12-30', status: 'ready', version: 1,
      open_checks: [], sent_at: '2026-12-30T06:00:00Z',
      content: { items: [dayLine] },
      photos: [],
      replies: daonReply ? [{ request_id: 'req1', body: '감사해요', status: 'received', created_at: '2026-12-30T07:00:00Z' }] : [],
    },
    {
      id: 'n-narae', child_id: 'narae', note_date: '2026-12-30', status: 'ready', version: 1,
      open_checks: [], sent_at: '2026-12-30T06:00:00Z',
      content: { items: [dayLine, { key: 'child', label: '아이의 하루', value: '탑을 쌓았어요', source: { type: 'teacher_input' } }] },
      photos: [],
      replies: [],
    },
    {
      id: 'n-gaon', child_id: 'gaon', note_date: '2026-12-30', status: 'ready', version: 1,
      open_checks: [], sent_at: '2026-12-30T06:00:00Z',
      content: { items: [dayLine] },
      photos: [{ photo_id: 'p-gaon', file_url: '/gaon.jpg', caption: '가온 사진' }],
      replies: [],
    },
  ];
  const extractNames = (html) => [...html.matchAll(/가온|나래|다온/g)].map((m) => m[0]);

  const commonMocks = {
    '@tanstack/react-query': `
      export const useQuery = () => ({ data: undefined, isPending: false, isError: false });
      export const useQueries = () => [];
      export const useMutation = () => ({ isPending: false, mutate: () => {} });
      export const useQueryClient = () => ({ setQueryData: () => {}, invalidateQueries: () => {} });
    `,
    'react-router': `
      export const Link = ({ children, ...p }) => <a {...p}>{children}</a>;
      export const Navigate = () => null;
      export const useLocation = () => ({ state: null, search: '' });
      export const useNavigate = () => () => {};
      export const useParams = () => ({});
      export const useSearchParams = () => [new URLSearchParams('date=2026-12-30'), () => {}];
    `,
    '@/api/client': `
      export const api = async () => ({});
      export class ApiError extends Error {};
      export const uuid = () => 'u';
      export const getToken = () => null;
      export const getRefresh = () => null;
      export const setToken = () => {};
      export const setRefresh = () => {};
      export const refreshSession = async () => false;
      export const sendQuietly = async () => {};
      export const serverUp = async () => true;
      export const isServerDown = () => false;
    `,
    '@/api/staff': `export const calendarQuery = () => ({}); export const useClosedDays = () => [];`,
    '@/api/feed': `export const usePhotoUrl = () => ({ data: undefined });`,
    '@/api/notes': `
      export const loadInputId = () => null;
      export const saveInputId = () => {};
      export const clearInputId = () => {};
      export const fetchNotes = async () => [];
      export const notesQueryOptions = () => ({ queryKey: ['notes'] });
      export const replaceNote = (n) => (p) => p;
      export const useNotes = () => ({ data: globalThis.__orderNotes, isLoading: false, isError: false });
    `,
    '@/api/requests': `export const useRequest = () => ({});`,
    '@/api/reviews': `export const findCardsOf = async () => new Map(); export const useCardsOf = () => ({});`,
    '@/components/Toast': `export const useToast = () => () => {};`,
    '@/components/Sheet': `export const Sheet = ({ children }) => <div>{children}</div>;`,
    '@/v2/live/media': `
      export const AiLine = () => null;
      export const EditField = () => null;
      export const Face = () => null;
      export const LenNote = () => null;
      export const NoClass = () => null;
      export const lenOf = (s) => s.length;
      export const thisWeek = () => ({ today: '2026-12-30' });
      export const dayLong = (d) => d;
      export const useClassId = () => 'r1';
      export const useKids = () => ({ data: ${JSON.stringify(kids)} });
      export const useMealPhotos = () => ({ data: [] });
    `,
    '@/v2/live/NoteCorrectSheet': `export const NoteCorrectSheet = () => null;`,
    '@/v2/live/OnState': `
      export const OnState = () => null;
      export const LoadFail = () => null;
      export const LoadFailLine = () => null;
      export const Fail = ({ children }) => <p>{children}</p>;
      export const Who = () => null;
    `,
    '@/v2/live/Icons': `export const Back = () => null; export const Chev = () => null;`,
    '@/app/session': `export const useSession = () => ({ user: { id: 't1', role: 'teacher', classroom_ids: ['r1'] } });`,
    '@/api/cards': `export const useDraft = () => ({}); export const directorSpoke = () => false;`,
    '@/v2/live/CareLines': `export const CareLines = () => null;`,
  };

  // 1) SentList
  globalThis.__orderNotes = makeNotes(false);
  const sentMod = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { SentList } from '@/v2/live/SentNotesV2';
    export const render = () => renderToStaticMarkup(<SentList />);
  `, commonMocks);
  const sentHtml = sentMod.render();
  const sentRows = sentHtml.match(/<div class="list">[\s\S]*<\/div>/)?.[0] ?? '';
  assert.deepEqual(extractNames(sentRows), ['가온', '나래', '다온'], '보낸 알림장 순서');

  // 2) SentList with reply on 다온 -> 다온 first, then 가온, 나래
  globalThis.__orderNotes = makeNotes(true);
  const sentReplyHtml = sentMod.render();
  const sentReplyRows = sentReplyHtml.match(/<div class="list">[\s\S]*<\/div>/)?.[0] ?? '';
  assert.deepEqual(extractNames(sentReplyRows), ['다온', '가온', '나래'], '답장 온 아이 우선 + 사진만/글 가나다순');

  // 3) SendPreview
  const previewNotes = makeNotes(false);
  const previewMod = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { SendPreview } from '@/v2/live/NotesFlowV2';
    export const render = (notes) => renderToStaticMarkup(<SendPreview notes={notes} />);
  `, commonMocks);
  const previewHtml = previewMod.render(previewNotes);
  const previewSection = previewHtml.match(/아이별 내용 보기[\s\S]*<\/details>/)?.[0] ?? '';
  assert.deepEqual(extractNames(previewSection), ['가온', '나래', '다온'], '미리보기 순서');

  // 4) NoteCheckV2 (own group auto-opens because first is empty and own has gaon + narae)
  const checkMod = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import NoteCheckV2 from '@/v2/live/NoteCheckV2';
    export const render = () => renderToStaticMarkup(<NoteCheckV2 />);
  `, {
    ...commonMocks,
    '@/v2/live/NotesFlowV2': `
      export const NoteSteps = () => null;
      export const NotesHeader = () => null;
      export const SendPreview = () => null;
      export const useTodayNotes = () => ({ data: globalThis.__checkNotes, isLoading: false, isError: false });
    `,
  });
  globalThis.__checkNotes = makeNotes(false).map((n) => ({ ...n, status: 'needs_check', sent_at: null }));
  const checkHtml = checkMod.render();
  const ownStart = checkHtml.indexOf('aria-label="아이별 내용이 있는 아이"');
  const commonStart = checkHtml.indexOf('aria-label="반 공통 내용만 있는 아이"');
  assert.ok(ownStart >= 0, '아이별 내용이 있는 아이 묶음이 열려야 함');
  const ownSection = checkHtml.slice(ownStart, commonStart > ownStart ? commonStart : checkHtml.length);
  const ownNames = [...ownSection.matchAll(/<span class="t f1"[^>]*>(가온|나래|다온)<\/span>/g)].map((m) => m[1]);
  assert.deepEqual(ownNames, ['가온', '나래'], '확인 화면에서 사진만 있는 가온이 글 있는 나래보다 앞이어야 함');
});
