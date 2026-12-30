import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test, { afterEach, beforeEach } from 'node:test';
import { createMemoryRouter } from 'react-router';
import { fixture } from './render.mjs';

const { useScreenEntry } = await fixture(`
  export { useScreenEntry } from '@/features/common/useScreenEntry';
`, {
  react: `
    export const useEffect = (fn) => { globalThis.__seCleanups.push(fn()); };
  `,
  'react-router': `
    export const useLocation = () => ({ key: globalThis.__seKey });
    export const useMatches = () => globalThis.__seMatches;
    export const useMatch = (p) => (p === '/director/overview' && globalThis.__seOverview ? {} : null);
  `,
  '@capacitor/core': `export const Capacitor = { isNativePlatform: () => false };`,
  '@tanstack/react-query': `
    export const useQueryClient = () => ({
      getQueryCache: () => ({
        findAll: () => [],
        subscribe: () => () => {},
      }),
    });
  `,
  '@/api/client': `export const getToken = () => 'test-token';`,
});

// router.tsx 원문의 라우트 트리를 그대로 쓰되, 화면 파일(.css 포함)의 lazy import만 빈 컴포넌트로 바꾼다.
const routerSource = await readFile(new URL('../src/app/router.tsx', import.meta.url), 'utf8');
const stubbedRouterSource = routerSource.replace(/import\("[^"]+"\)/g, 'Promise.resolve({ default: () => null })');
const { router: rawRoutes } = await fixture(stubbedRouterSource, {
  react: `
    export * from 'react';
    export const lazy = () => () => null;
  `,
  'react-router': `
    export const createBrowserRouter = (routes) => routes;
    export const Navigate = () => null;
    export const useLocation = () => ({ search: '' });
  `,
  '@/components/DraftLeaveGuard': `export const DraftLeaveGuard = () => null;`,
  '@/app/session': `export const HOME = {}; export const useSession = () => ({ role: null, account: null });`,
  '@/features/common/Guard': `export const Guard = ({ children }) => children;`,
  '@/layouts/RoleLayout': `export const RoleLayout = () => null;`,
  '@/layouts/StaffLayout': `export const StaffLayout = () => null;`,
  '@/components/RouteError': `export const RouteError = () => null;`,
  '@/config/features': `export const SHOW_OPTIONAL_FEATURES = true;`,
});

const runScreenEntry = (matches, overview = false) => {
  const sent = [];
  globalThis.__seKey = Math.random().toString(36);
  globalThis.__seMatches = matches;
  globalThis.__seOverview = overview;
  globalThis.__seCleanups = [];
  globalThis.window = {
    setTimeout: (fn) => { fn(); return 0; },
    clearTimeout: () => {},
  };
  globalThis.fetch = (url, opts) => {
    sent.push({ url, body: JSON.parse(opts.body) });
    return Promise.resolve({ ok: true });
  };
  useScreenEntry(false);
  return sent;
};

beforeEach(() => {
  globalThis.__seCleanups = [];
});

afterEach(() => {
  for (const c of globalThis.__seCleanups ?? []) if (typeof c === 'function') c();
  delete globalThis.__seKey;
  delete globalThis.__seMatches;
  delete globalThis.__seOverview;
  delete globalThis.__seCleanups;
  delete globalThis.window;
  delete globalThis.fetch;
});

test('[TEST] 바깥 가드로 한 겹 싸도 화면 통계 번호 12.1이 0.12.1이 아니라 12.1로 보내져요', () => {
  const sent = runScreenEntry([{ id: '0' }, { id: '0-12' }, { id: '0-12-1' }], true);
  assert.equal(sent.length, 1);
  assert.match(sent[0].url, /\/api\/v1\/telemetry\/screens$/);
  assert.deepEqual(sent[0].body.route_kind, [12, 1]);
  assert.equal(sent[0].body.route_kind.join('.'), '12.1');
});

test('[TEST] 실제 router 화면들의 통계 번호가 한 겹 싸기 전과 모두 같아요', () => {
  const paths = ['/director/overview', '/teacher/home', '/parent/home', '/account', '/director/inbox/c1'];
  for (const path of paths) {
    const wrapped = createMemoryRouter(rawRoutes, { initialEntries: [path] });
    const unwrapped = createMemoryRouter(rawRoutes[0].children, { initialEntries: [path] });
    const expected = unwrapped.state.matches.at(-1).route.id.split('-').map(Number);
    const wrappedMatches = wrapped.state.matches.map((m) => ({ id: m.route.id }));
    const sent = runScreenEntry(wrappedMatches, path === '/director/overview');
    assert.equal(sent.length, 1, path);
    assert.deepEqual(sent[0].body.route_kind, expected, `${path}: ${sent[0].body.route_kind.join('.')} !== ${expected.join('.')}`);
  }
});
