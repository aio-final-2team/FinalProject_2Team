import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const evalInterval = (ri, data) => (typeof ri === 'function' ? ri({ state: { data } }) : ri);

/* ── Shared stateful React hook harness for data.ts / session.tsx tests ── */
const REACT_MOCK = `
  const state = {
    slots: [],
    idx: 0,
    pendingEffects: [],
    cleanups: [],
    sub: null,
  };
  globalThis.__reactHooks = state;
  const depsEqual = (a, b) => {
    if (!a || !b || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) if (!Object.is(a[i], b[i])) return false;
    return true;
  };
  export const beginRender = () => { state.idx = 0; };
  export const resetHooks = () => {
    for (const c of state.cleanups) try { c(); } catch {}
    state.slots = [];
    state.idx = 0;
    state.pendingEffects = [];
    state.cleanups = [];
    state.sub = null;
  };
  export const flushEffects = () => {
    const queue = state.pendingEffects.splice(0);
    for (const item of queue) {
      if (item.slot.cleanup) try { item.slot.cleanup(); } catch {}
      const cleanup = item.fn();
      item.slot.cleanup = typeof cleanup === 'function' ? cleanup : undefined;
      if (item.slot.cleanup) state.cleanups.push(item.slot.cleanup);
    }
  };
  export const createContext = (def) => {
    const Provider = ({ value, children }) => children ?? null;
    return { Provider, _default: def };
  };
  export const useContext = (ctx) => ctx._default;
  export const useState = (init) => {
    const i = state.idx++;
    if (!(i in state.slots)) {
      state.slots[i] = { kind: 'state', value: typeof init === 'function' ? init() : init };
    }
    const slot = state.slots[i];
    const set = (next) => {
      slot.value = typeof next === 'function' ? next(slot.value) : next;
    };
    return [slot.value, set];
  };
  export const useEffect = (fn, deps) => {
    const i = state.idx++;
    const prev = state.slots[i];
    if (!prev || !deps || !depsEqual(prev.deps, deps)) {
      const slot = prev ?? { kind: 'effect', deps: undefined, cleanup: undefined };
      slot.deps = deps;
      state.slots[i] = slot;
      state.pendingEffects.push({ slot, fn });
    }
  };
  export const useSyncExternalStore = (subscribe, getSnapshot) => {
    state.sub = subscribe;
    return getSnapshot();
  };
`;

const TQ_MOCK = `
  export const useQuery = (opts) => {
    globalThis.__capturedQueries.push(opts);
    const key = opts.queryKey?.[0];
    if (key === 'me') return globalThis.__meResult ?? {};
    if (key === 'parent-notes') return globalThis.__notesResult ?? {};
    if (key === 'calendar') {
      if (opts.enabled === false) return { data: undefined };
      const raw = globalThis.__calendarResult ?? { items: [], closed_days: [] };
      return { data: opts.select ? opts.select(raw) : raw };
    }
    return {};
  };
  export const useQueries = () => [];
  export const useQueryClient = () => ({
    clear: () => { globalThis.__qcCleared = (globalThis.__qcCleared ?? 0) + 1; },
    invalidateQueries: () => {},
  });
`;

const STAFF_MOCK = `
  export const kstDate = (n = 0) => {
    const base = globalThis.__todayDate ?? '2026-12-30';
    if (n === 0) return base;
    const t = new Date(base + 'T12:00:00Z');
    t.setUTCDate(t.getUTCDate() + n);
    return t.toISOString().slice(0, 10);
  };
  export const kstDay = (s) => String(s).slice(0, 10);
  export const calendarQuery = (from, to) => ({
    queryKey: ['calendar', from, to],
    refetchInterval: 15_000,
    refetchOnWindowFocus: 'always',
    queryFn: async () => ({ items: [], closed_days: [] }),
  });
`;

async function loadDataModule() {
  return fixture(`
    export { useChild, useNotesOn } from '@/v2/parent/data';
    export { beginRender, flushEffects, resetHooks } from 'react';
  `, {
    react: REACT_MOCK,
    '@tanstack/react-query': TQ_MOCK,
    '@/api/client': `export const api = async () => ({});`,
    '@/api/requests': `export const useMyRequests = () => ({}); export const useRequest = () => ({});`,
    '@/api/staff': STAFF_MOCK,
    '@/api/bus': `export const busPollInterval = () => false; export const childBus = async () => ({ running: false, stops: [] });`,
    '@/config/features': `export const SHOW_OPTIONAL_FEATURES = false;`,
    '@/assets/brand/motion/buddy-ring.svg?url': `export default 'buddy.svg';`,
  });
}

async function loadSessionAndDataModule() {
  return fixture(`
    export { SessionProvider } from '@/app/session';
    export { useChild } from '@/v2/parent/data';
    export { beginRender, flushEffects, resetHooks } from 'react';
  `, {
    react: REACT_MOCK,
    '@tanstack/react-query': TQ_MOCK,
    '@/api/client': `
      export const api = async () => ({});
      export const getRefresh = () => null;
      export const refreshSession = async () => null;
      export const serverUp = async () => true;
      export const setRefresh = () => {};
      export const setToken = () => {};
    `,
    '@/api/account': `export const switchMembership = async () => ({});`,
    '@/app/push': `export const dropPush = () => {};`,
    '@/components/RestoreFailed': `export const RestoreFailed = () => null;`,
    '@/api/requests': `export const useMyRequests = () => ({}); export const useRequest = () => ({});`,
    '@/api/staff': STAFF_MOCK,
    '@/api/bus': `export const busPollInterval = () => false; export const childBus = async () => ({ running: false, stops: [] });`,
    '@/config/features': `export const SHOW_OPTIONAL_FEATURES = false;`,
    '@/assets/brand/motion/buddy-ring.svg?url': `export default 'buddy.svg';`,
  });
}

function makeStorage(throwing = false) {
  const store = new Map();
  const fail = () => { throw new Error('storage blocked'); };
  return {
    store,
    api: {
      getItem: (k) => (throwing ? fail() : store.has(k) ? store.get(k) : null),
      setItem: (k, v) => { if (throwing) fail(); store.set(k, String(v)); },
      removeItem: (k) => { if (throwing) fail(); store.delete(k); },
      clear: () => { if (throwing) fail(); store.clear(); },
    },
  };
}

function setupSessionStorage(throwing = false) {
  const s = makeStorage(throwing);
  globalThis.sessionStorage = s.api;
  return s.store;
}

function setupWindowAndDocument() {
  const win = new EventTarget();
  const doc = new EventTarget();
  Object.defineProperty(doc, 'visibilityState', { value: 'visible', writable: true, configurable: true });
  globalThis.window = win;
  globalThis.document = doc;
  return { win, doc };
}

/* ── 1. Smart polling: weekday vs closed/weekend + mount/focus refresh ── */
test('[TEST] 홈(useChild) 알림장 폴링은 평일에 안 온 아이가 있을 때만 15초로 돌고, 다 오거나 쉬는 날이면 멈춘다', async () => {
  const mod = await loadDataModule();
  const { useChild, resetHooks } = mod;
  const origWin = globalThis.window;
  const origDoc = globalThis.document;
  setupWindowAndDocument();
  try {
    // Regular weekday (Wednesday)
    resetHooks();
    setupSessionStorage();
    globalThis.__todayDate = '2026-12-30';
    globalThis.__calendarResult = { items: [], closed_days: [] };

    // Single child
    globalThis.__capturedQueries = [];
    globalThis.__meResult = { data: { user: { display_name: '보호자' }, children: [{ id: 'c1', display_name: '하늘', classroom_id: 'r1' }] } };
    globalThis.__notesResult = { data: [], isPending: false };
    mod.beginRender();
    useChild(true);
    const singleOpts = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'parent-notes');
    const calOpts = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'calendar');
    assert.ok(singleOpts, 'parent-notes query must exist');
    assert.equal(evalInterval(singleOpts.refetchInterval, []), 15_000, '아직 안 온 아이가 있으면 15초');
    assert.equal(evalInterval(singleOpts.refetchInterval, [{ child_id: 'c1' }]), false, '외동 알림장 도착 시 멈춤');
    assert.equal(singleOpts.refetchOnMount, 'always', '재진입 시 정정 반영을 위해 always');
    assert.equal(singleOpts.refetchOnWindowFocus, 'always', '앱 복귀 시 정정 반영을 위해 always');
    assert.ok(calOpts, '평일 대기 중에는 쉬는 날 여부를 확인해야 함');
    assert.equal(calOpts.refetchInterval, false, '달력 조회 자체가 15초 폴링되면 안 됨');

    // Two children
    resetHooks();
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
    mod.beginRender();
    useChild(true);
    const twoOpts = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'parent-notes');
    assert.equal(evalInterval(twoOpts.refetchInterval, []), 15_000, '둘 다 없으면 15초');
    assert.equal(evalInterval(twoOpts.refetchInterval, [{ child_id: 'noel' }]), 15_000, '한 아이만 왔으면 15초');
    assert.equal(evalInterval(twoOpts.refetchInterval, [{ child_id: 'bada' }, { child_id: 'noel' }]), false, '둘 다 왔으면 멈춤');

    // Weekend (Saturday 2026-12-26 & Sunday 2026-12-27): no polling and calendar query not enabled
    for (const wk of ['2026-12-26', '2026-12-27']) {
      resetHooks();
      globalThis.__todayDate = wk;
      globalThis.__calendarResult = { items: [], closed_days: [] };
      globalThis.__capturedQueries = [];
      mod.beginRender();
      useChild(true);
      const wkNotes = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'parent-notes');
      const wkCal = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'calendar');
      assert.equal(evalInterval(wkNotes.refetchInterval, []), false, `주말(${wk})에는 알림장 폴링 중단`);
      if (wkCal) assert.equal(wkCal.enabled, false, `주말(${wk})에는 달력 조회도 꺼야 함`);
    }

    // Weekday holiday (2027-01-01 Friday, New Year's Day)
    resetHooks();
    globalThis.__todayDate = '2027-01-01';
    globalThis.__calendarResult = { items: [], closed_days: ['2027-01-01'] };
    globalThis.__capturedQueries = [];
    mod.beginRender();
    useChild(true);
    const holNotes = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'parent-notes');
    const holCal = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'calendar');
    assert.equal(evalInterval(holNotes.refetchInterval, []), false, '평일 휴원일·공휴일에는 알림장 폴링 중단');
    assert.ok(holCal, '평일에는 쉬는 날을 확인해야 함');
    assert.equal(holCal.refetchInterval, false, '달력 조회는 폴링하면 안 됨');
  } finally {
    resetHooks();
    globalThis.__todayDate = '2026-12-30';
    globalThis.__calendarResult = { items: [], closed_days: [] };
    globalThis.window = origWin;
    globalThis.document = origDoc;
  }
});

test('[TEST] 알림장 상세(NoteV2)는 오늘 보고 있는 아이 것만 대기하고, 쉬는 날·지난 날은 폴링하지 않는다', async () => {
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
    '@/api/staff': `export const kstDate = (n = 0) => n === 0 ? (globalThis.__todayDate ?? '2026-12-30') : '2026-12-29'; export const kstDay = (s) => String(s).slice(0, 10);`,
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

  try {
    // Today weekday: watch ONLY viewed child c1 (not sibling c2)
    globalThis.__todayDate = '2026-12-30';
    globalThis.__noteDate = '2026-12-30';
    globalThis.__calendarResult = { items: [], closed_days: [] };
    globalThis.__capturedQueries = [];
    globalThis.__notesResult = { data: [], isPending: false, isError: false };
    render();
    const todayOpts = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'parent-notes');
    assert.ok(todayOpts);
    assert.equal(evalInterval(todayOpts.refetchInterval, []), 15_000, '보고 있는 아이 알림장이 아직 없으면 15초');
    assert.equal(evalInterval(todayOpts.refetchInterval, [{ child_id: 'c1' }]), false, '보고 있는 아이 c1 도착 시 형제 c2와 무관하게 중단');
    assert.equal(evalInterval(todayOpts.refetchInterval, [{ child_id: 'c2' }]), 15_000, '형제 c2만 오고 c1은 아직 없으면 계속 대기');
    assert.equal(todayOpts.refetchOnMount, 'always');
    assert.equal(todayOpts.refetchOnWindowFocus, 'always');

    // Today holiday: no polling
    globalThis.__todayDate = '2027-01-01';
    globalThis.__noteDate = '2027-01-01';
    globalThis.__calendarResult = { items: [], closed_days: ['2027-01-01'] };
    globalThis.__capturedQueries = [];
    render();
    const holOpts = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'parent-notes');
    assert.ok(holOpts);
    assert.equal(evalInterval(holOpts.refetchInterval, []), false, '쉬는 날에는 상세에서도 폴링 중단');

    // Past date: no polling and calendar query disabled
    globalThis.__todayDate = '2026-12-30';
    globalThis.__noteDate = '2026-12-20';
    globalThis.__calendarResult = { items: [], closed_days: [] };
    globalThis.__capturedQueries = [];
    render();
    const pastOpts = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'parent-notes');
    const pastCal = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'calendar');
    assert.ok(pastOpts);
    assert.equal(evalInterval(pastOpts.refetchInterval, []), false, '지난 날 알림장은 폴링하지 않아야 함');
    if (pastCal) assert.equal(pastCal.enabled, false, '지난 날 상세에서는 달력을 조회하지 않아야 함');
    assert.equal(pastOpts.refetchOnMount, 'always');
    assert.equal(pastOpts.refetchOnWindowFocus, 'always');
  } finally {
    globalThis.__todayDate = '2026-12-30';
    globalThis.__calendarResult = { items: [], closed_days: [] };
  }
});

/* ── 2. Error must NOT overwrite existing data (HomeV2, NoteV2, TodayTodo) ── */
test('[TEST] 홈(HomeV2)은 useChild(true)를 부르고, 이미 받은 데이터가 있으면 me·today 재조회 실패에도 화면을 덮지 않는다', async () => {
  globalThis.__homeChildArgs = [];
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
    '@/lib/kstToday': `export const useKstToday = () => globalThis.__homeToday ?? '2026-12-30';`,
    '@/components/AuthPhoto': `export const AuthPhoto = () => null;`,
    '@/components/Brand': `export const Buddy = () => null; export const MainLogo = () => null;`,
    '@/v2/parent/ParentV2Layout': `export const Ic = { bell: null, video: null, chev: null };`,
    '@/v2/parent/Todo': `export const TodayTodo = ({ note }) => <div>{note}</div>; export const useKidPrefix = () => () => '';`,
    '@/v2/parent/data': `
      export const hm = () => '15:00';
      export const noteItem = (n, k) => n.content.items.find((i) => i.key === k)?.value || '';
      export const useBus = () => ({ data: undefined });
      export const useChild = (refresh) => { globalThis.__homeChildArgs.push(refresh); return globalThis.__homeChild; };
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
  const todayOk = { isPending: false, isError: false, data: [sampleNote], refetch: () => {} };

  // Note already arrived + today refetch error
  globalThis.__homeChild = { me: meOk, today: { ...todayOk, isError: true }, child: { id: 'c1', display_name: '하늘' }, note: sampleNote };
  const htmlWithNote = render();
  assert.equal(globalThis.__homeChildArgs.at(-1), true, 'HomeV2는 useChild(true)를 호출해 홈 폴링을 켜야 함');
  assert.match(htmlWithNote, /유지될 알림장 본문/);
  assert.doesNotMatch(htmlWithNote, /오늘 소식을 불러오지 못했어요/);

  // Empty array already received + today refetch error
  globalThis.__homeChild = { me: meOk, today: { isPending: false, isError: true, data: [], refetch: () => {} }, child: { id: 'c1', display_name: '하늘' }, note: undefined };
  const htmlEmpty = render();
  assert.match(htmlEmpty, /아직 도착하지 않았어요/);
  assert.doesNotMatch(htmlEmpty, /오늘 소식을 불러오지 못했어요/);

  // me already received + me refetch error
  globalThis.__homeChild = { me: { ...meOk, isError: true }, today: todayOk, child: { id: 'c1', display_name: '하늘' }, note: sampleNote };
  const htmlMeKept = render();
  assert.match(htmlMeKept, /유지될 알림장 본문/);
  assert.doesNotMatch(htmlMeKept, /오늘 소식을 불러오지 못했어요/);

  // No me data yet + initial me error -> show error screen
  globalThis.__homeChild = { me: { isPending: false, isError: true, data: undefined, refetch: () => {} }, today: todayOk, child: undefined, note: undefined };
  const htmlMeFail = render();
  assert.match(htmlMeFail, /오늘 소식을 불러오지 못했어요/);

  // No today data yet + initial today error -> show error screen
  globalThis.__homeChild = { me: meOk, today: { isPending: false, isError: true, data: undefined, refetch: () => {} }, child: { id: 'c1', display_name: '하늘' }, note: undefined };
  const htmlFirstFail = render();
  assert.match(htmlFirstFail, /오늘 소식을 불러오지 못했어요/);

  // HomeV2 header date follows useKstToday()
  globalThis.__homeToday = '2026-12-31';
  globalThis.__homeChild = { me: meOk, today: todayOk, child: { id: 'c1', display_name: '하늘' }, note: sampleNote };
  const htmlNextDay = render();
  assert.match(htmlNextDay, /12월 31일/, 'HomeV2 머리 날짜는 useKstToday() 결과를 따라야 함');
  globalThis.__homeToday = '2026-12-30';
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

test('[TEST] 오늘 하원·투약(TodayTodo)은 이미 받은 요청이 있으면 재조회 실패(isError)에도 오류 화면으로 덮지 않는다', async () => {
  const { render } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { TodayTodo } from '@/v2/parent/Todo';
    export const render = () => renderToStaticMarkup(<TodayTodo />);
  `, {
    'react-router': `export const Link = ({ children, ...p }) => <a {...p}>{children}</a>;`,
    '@/api/requests': `export const TYPE_LABEL = { pickup: '하원', medication: '투약' }; export const reqTitle = (x) => x; export const useRequest = () => ({ data: undefined });`,
    '@/api/orgPhone': `export const useOrgPhone = () => ({ data: undefined });`,
    '@/api/account': `export const RELATION_LABEL = {};`,
    '@/api/staff': `export const kstDate = () => '2026-12-30'; export const kstDay = (x) => String(x).slice(0, 10); export const useCalendar = () => ({}); export const useChecking = () => [];`,
    '@/v2/parent/data': `
      export const consultStart = () => null;
      export const isOpen = (r) => r.status !== 'completed' && r.status !== 'rejected';
      export const useTodayRequests = () => globalThis.__todoReqs;
      export const useChild = () => ({ child: { id: 'c1', display_name: '하늘' }, kids: [{ id: 'c1', display_name: '하늘' }] });
      export const when = (x) => x;
    `,
    '@/v2/parent/ParentV2Layout': `export const Ic = {};`,
    '@/v2/parent/BState': `export const BState = ({ children }) => <section data-bstate="1">{children}</section>;`,
  });

  const pickupReq = {
    id: 'p1',
    type: 'pickup',
    status: 'received',
    status_label: '확인 대기',
    title: '[TEST] 할머니 하원',
    care_date: '2026-12-30',
    updated_at: '2026-12-30T01:00:00Z',
  };

  // Case A: data present with item + refetch error -> keep item
  globalThis.__todoReqs = {
    actNow: [],
    items: [pickupReq],
    reqs: { isPending: false, isError: true, failureCount: 2, data: { items: [pickupReq] }, refetch: () => {} },
  };
  const htmlKept = render();
  assert.match(htmlKept, /할머니 하원/);
  assert.doesNotMatch(htmlKept, /확인할 일을 불러오지 못했어요/);

  // Case B: empty array already received + refetch error -> keep empty tiles
  globalThis.__todoReqs = {
    actNow: [],
    items: [],
    reqs: { isPending: false, isError: true, failureCount: 2, data: { items: [] }, refetch: () => {} },
  };
  const htmlEmpty = render();
  assert.match(htmlEmpty, /오늘 하원 요청이 없어요/);
  assert.doesNotMatch(htmlEmpty, /확인할 일을 불러오지 못했어요/);

  // Case C: no data yet + error -> show error screen
  globalThis.__todoReqs = {
    actNow: [],
    items: [],
    reqs: { isPending: false, isError: true, failureCount: 2, data: undefined, refetch: () => {} },
  };
  const htmlErr = render();
  assert.match(htmlErr, /확인할 일을 불러오지 못했어요/);

  // Case D: pending retry with no data yet -> show error screen
  globalThis.__todoReqs = {
    actNow: [],
    items: [],
    reqs: { isPending: true, isError: false, failureCount: 1, data: undefined, refetch: () => {} },
  };
  const htmlRetry = render();
  assert.match(htmlRetry, /확인할 일을 불러오지 못했어요/);
});

/* ── 3. Child lock (with real deps-checking useEffect) + manual pick + logout/switch clear ── */
test('[TEST] 다자녀 보호자가 아이를 고르지 않아도 한 번 보여 준 아이는 바뀌지 않고, 수동 선택도 유지된다', async () => {
  const mod = await loadDataModule();
  const { useChild, beginRender, flushEffects, resetHooks } = mod;
  const kids = [
    { id: 'bada', display_name: '바다', classroom_id: 'r1' },
    { id: 'noel', display_name: '노을', classroom_id: 'r2' },
  ];
  const origWin = globalThis.window;
  const origDoc = globalThis.document;
  setupWindowAndDocument();
  try {
    // Case A: Initially neither child has a note -> shows 바다 -> later 노을 gets note first -> stays on 바다
    resetHooks();
    setupSessionStorage();
    globalThis.__todayDate = '2026-12-30';
    globalThis.__capturedQueries = [];
    globalThis.__meResult = { data: { user: { display_name: '보호자' }, children: kids } };
    globalThis.__notesResult = { data: [], isPending: false };
    beginRender();
    const firstA = useChild(true);
    assert.equal(firstA.child?.id, 'bada');
    flushEffects();

    globalThis.__notesResult = { data: [{ id: 'n2', child_id: 'noel', note_date: '2026-12-30', sent_at: '2026-12-30T06:00:00Z' }], isPending: false };
    beginRender();
    const afterA = useChild(true);
    assert.equal(afterA.child?.id, 'bada', '둘째 알림장이 먼저 와도 보던 첫째가 바뀌면 안 됨');
    flushEffects();

    // Manual pick switches to 노을 and stays on 노을
    afterA.pick('noel');
    beginRender();
    const pickedA = useChild(true);
    assert.equal(pickedA.child?.id, 'noel', '수동으로 고른 아이로 바뀌어야 함');
    flushEffects();
    globalThis.__notesResult = {
      data: [
        { id: 'n1', child_id: 'bada', note_date: '2026-12-30', sent_at: '2026-12-30T06:01:00Z' },
        { id: 'n2', child_id: 'noel', note_date: '2026-12-30', sent_at: '2026-12-30T06:00:00Z' },
      ],
      isPending: false,
    };
    beginRender();
    assert.equal(useChild(true).child?.id, 'noel', '재조회 뒤에도 수동 선택 아이가 유지돼야 함');

    // Case B: While today.data is undefined (loading), must NOT lock first child early; once 노을's note loads, picks 노을 and locks it (tests real deps change!)
    resetHooks();
    setupSessionStorage();
    globalThis.__capturedQueries = [];
    globalThis.__notesResult = { data: undefined, isPending: true };
    beginRender();
    useChild(true);
    flushEffects();

    globalThis.__notesResult = { data: [{ id: 'n2', child_id: 'noel', note_date: '2026-12-30', sent_at: '2026-12-30T06:00:00Z' }], isPending: false };
    beginRender();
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
    beginRender();
    const afterB = useChild(true);
    assert.equal(afterB.child?.id, 'noel', '둘째가 먼저 보여진 뒤 첫째가 와도 유지돼야 함');
  } finally {
    resetHooks();
    globalThis.window = origWin;
    globalThis.document = origDoc;
  }
});

test('[TEST] 로그아웃하거나 다른 보호자로 로그인하면 고른 아이 기억(yuchion.p2.child·메모리)을 비운다', async () => {
  const mod = await loadSessionAndDataModule();
  const { SessionProvider, useChild, beginRender, flushEffects, resetHooks } = mod;
  const kids = [
    { id: 'bada', display_name: '바다', classroom_id: 'r1' },
    { id: 'noel', display_name: '노을', classroom_id: 'r2' },
  ];
  const user1 = { id: 'p1', role: 'parent', display_name: '보호자1', org_id: 'o1', classroom_ids: [] };
  const user2 = { id: 'p2', role: 'parent', display_name: '보호자2', org_id: 'o1', classroom_ids: [] };
  const origWin = globalThis.window;
  const origDoc = globalThis.document;
  const origLocal = globalThis.localStorage;
  const { win } = setupWindowAndDocument();
  globalThis.localStorage = makeStorage(false).api;

  try {
    // 1) Normal sessionStorage: login -> auto-lock 바다 -> signOut -> re-login with 노을 note -> shows 노을
    resetHooks();
    const store = setupSessionStorage(false);
    store.set('yuchion.user', JSON.stringify(user1));
    globalThis.__todayDate = '2026-12-30';
    globalThis.__capturedQueries = [];
    globalThis.__meResult = { data: { user: { display_name: '보호자1' }, children: kids } };
    globalThis.__notesResult = { data: [], isPending: false };

    beginRender();
    const sessionEl1 = SessionProvider({ children: null });
    const session1 = sessionEl1.props.value;
    const child1 = useChild(true);
    flushEffects();
    assert.equal(child1.child?.id, 'bada');
    assert.equal(store.get('yuchion.p2.child'), 'bada', '첫 응답 후 자동 고정');

    // Same user token refresh keeps picked child
    win.dispatchEvent(new CustomEvent('yuchion:session-refreshed', { detail: { access_token: 't1-ref', user: user1 } }));
    assert.equal(store.get('yuchion.p2.child'), 'bada', '같은 보호자 토큰 재발급은 고른 아이 유지');

    // Logout clears picked child
    session1.signOut();
    assert.equal(store.has('yuchion.p2.child'), false, '로그아웃 시 yuchion.p2.child 제거');

    resetHooks();
    globalThis.__notesResult = { data: [{ id: 'n2', child_id: 'noel', note_date: '2026-12-30', sent_at: '2026-12-30T06:00:00Z' }], isPending: false };
    beginRender();
    SessionProvider({ children: null });
    const childAfterRelogin = useChild(true);
    assert.equal(childAfterRelogin.child?.id, 'noel', '재로그인 후 알림장 온 둘째가 먼저 보여야 함');

    // 2) Switching to another guardian via acceptLogin clears picked child
    store.set('yuchion.user', JSON.stringify(user1));
    store.set('yuchion.p2.child', 'bada');
    resetHooks();
    beginRender();
    const sessionEl2 = SessionProvider({ children: null });
    sessionEl2.props.value.acceptLogin({ access_token: 't2', user: user2 });
    assert.equal(store.has('yuchion.p2.child'), false, '다른 보호자로 로그인 시 yuchion.p2.child 제거');

    // 3) Fallback memory (sessionStorage throws) also clears on signOut
    resetHooks();
    setupSessionStorage(true);
    globalThis.__notesResult = { data: [], isPending: false };
    beginRender();
    const memSessionEl = SessionProvider({ children: null });
    const memChild1 = useChild(true);
    flushEffects();
    assert.equal(memChild1.child?.id, 'bada');

    memSessionEl.props.value.signOut();
    resetHooks();
    globalThis.__notesResult = { data: [{ id: 'n2', child_id: 'noel', note_date: '2026-12-30', sent_at: '2026-12-30T06:00:00Z' }], isPending: false };
    beginRender();
    SessionProvider({ children: null });
    const memChild2 = useChild(true);
    assert.equal(memChild2.child?.id, 'noel', '저장소를 못 쓰는 환경에서도 로그아웃 뒤 메모리 고정이 비워져야 함');
  } finally {
    resetHooks();
    globalThis.window = origWin;
    globalThis.document = origDoc;
    globalThis.localStorage = origLocal;
  }
});

/* ── 4. Midnight rollover on parent home (useChild / useKstToday) ── */
test('[TEST] 자정이 지나거나 앱으로 돌아왔을 때 날짜가 바뀌면 홈 조회 날짜가 새 날로 넘어간다', async () => {
  const mod = await loadDataModule();
  const { useChild, beginRender, flushEffects, resetHooks } = mod;
  const origWin = globalThis.window;
  const origDoc = globalThis.document;
  const origSetTimeout = globalThis.setTimeout;
  const origClearTimeout = globalThis.clearTimeout;
  const timers = [];
  globalThis.setTimeout = (fn, ms) => {
    const entry = { fn, ms, cleared: false };
    timers.push(entry);
    return entry;
  };
  globalThis.clearTimeout = (t) => { if (t) t.cleared = true; };

  try {
    // Case A: midnight timer fires
    const { doc } = setupWindowAndDocument();
    resetHooks();
    setupSessionStorage();
    globalThis.__todayDate = '2026-12-30';
    globalThis.__calendarResult = { items: [], closed_days: [] };
    globalThis.__meResult = { data: { user: { display_name: '보호자' }, children: [{ id: 'c1', display_name: '하늘', classroom_id: 'r1' }] } };
    globalThis.__notesResult = { data: [], isPending: false };
    globalThis.__capturedQueries = [];

    beginRender();
    useChild(true);
    flushEffects();
    const before = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'parent-notes');
    assert.deepEqual(before?.queryKey, ['parent-notes', '2026-12-30']);
    const activeTimer = timers.find((t) => !t.cleared);
    assert.ok(activeTimer, '자정 감지 타이머가 예약돼야 함');

    globalThis.__todayDate = '2026-12-31';
    activeTimer.fn();
    globalThis.__capturedQueries = [];
    beginRender();
    useChild(true);
    const afterTimer = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'parent-notes');
    assert.deepEqual(afterTimer?.queryKey, ['parent-notes', '2026-12-31'], '자정 타이머 뒤 새 날로 넘어가야 함');

    // Case B: visibilitychange to visible after midnight
    timers.length = 0;
    resetHooks();
    globalThis.__todayDate = '2026-12-30';
    globalThis.__capturedQueries = [];
    beginRender();
    useChild(true);
    flushEffects();

    globalThis.__todayDate = '2026-12-31';
    doc.visibilityState = 'visible';
    doc.dispatchEvent(new Event('visibilitychange'));
    globalThis.__capturedQueries = [];
    beginRender();
    useChild(true);
    const afterResume = globalThis.__capturedQueries.find((q) => q.queryKey?.[0] === 'parent-notes');
    assert.deepEqual(afterResume?.queryKey, ['parent-notes', '2026-12-31'], '앱 복귀 시 날짜가 바뀌었으면 새 날로 넘어가야 함');

    // Direct msUntilKstMidnight calculation check
    const { msUntilKstMidnight } = await fixture(`export { msUntilKstMidnight } from '@/lib/kstToday';`, {
      '@/api/staff': `export const kstDate = () => '2026-12-30';`,
    });
    assert.equal(msUntilKstMidnight(Date.parse('2026-12-30T23:59:50+09:00')), 11_000, '23:59:50 KST -> 11초 뒤(1초 여유)');
    assert.equal(msUntilKstMidnight(Date.parse('2026-12-31T00:00:00+09:00')), 86_401_000, '00:00:00 KST -> 다음 자정+1초');
  } finally {
    resetHooks();
    globalThis.__todayDate = '2026-12-30';
    globalThis.setTimeout = origSetTimeout;
    globalThis.clearTimeout = origClearTimeout;
    globalThis.window = origWin;
    globalThis.document = origDoc;
  }
});

/* ── 5. ReviewSheet links use replace ── */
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

/* ── 6. Unified child note ordering across NoteCheckV2 (own + first), SendPreview, SentList ── */
test('[TEST] 확인(first·own)·미리보기·보낸 뒤 세 화면의 아이별 알림장 순서가 같다', async () => {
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
    '@/api/cards': `export const useDraft = () => ({}); export const directorSpoke = () => false; export const readInbox = async () => ({items:[],total:0});`,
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

  // 5) NoteCheckV2 (first group ordering: photo-only gaon, text narae, common-only daon)
  globalThis.__checkNotes = makeNotes(false).map((n) => ({
    ...n,
    status: 'needs_check',
    sent_at: null,
    open_checks: [{ id: `chk-${n.child_id}`, problem: '[TEST] 확인 필요' }],
  }));
  const firstHtml = checkMod.render();
  const firstStart = firstHtml.indexOf('aria-label="아이별 확인 사유"');
  assert.ok(firstStart >= 0, '먼저 확인할 아이 묶음이 있어야 함');
  const firstSection = firstHtml.slice(firstStart);
  const firstNames = [...firstSection.matchAll(/<span class="t"[^>]*>(가온|나래|다온)<\/span>/g)].map((m) => m[1]);
  assert.deepEqual(firstNames, ['가온', '나래', '다온'], '먼저 확인할 아이 묶음에서도 개별 사진만 있는 가온이 글 있는 나래·공통 다온보다 앞이어야 함');
});
