import assert from 'node:assert/strict';
import test from 'node:test';
import { createMemoryRouter } from 'react-router';
import { fixture } from './render.mjs';

const { backAction, openAfterEntry } = await fixture(`export { backAction, openAfterEntry } from '@/app/native';`, {
  '@capacitor/app': 'export const App = {};',
  '@capacitor/core': 'export const Capacitor = { isNativePlatform: () => false };',
  '@/app/router': 'export const router = {};',
  '@/app/session': 'export const HOME = { parent: "/parent/home", teacher: "/teacher/home", director: "/director/overview" }; export const savedUser = () => null;',
  '@/app/push': 'export const onPushTap = () => {}; export const startPush = async () => {};',
});

test('열린 시트가 있으면 홈에서도 시트만 닫아요', () => {
  assert.equal(backAction('/parent/home', { idx: 0, sheet: 'sheet-1' }), 'back');
  assert.equal(backAction('/parent/requests', { idx: 2, sheet: 'sheet-1' }), 'back');
});

test('앞 화면이 있으면 앞 화면으로 돌아가요', () => {
  assert.equal(backAction('/signup', { idx: 1 }), 'back');
  assert.equal(backAction('/parent/requests/new', { idx: 3 }), 'back');
});

test('홈과 로그인에서는 기록이 남아 있어도 앱을 내려놓아요', () => {
  for (const path of ['/login', '/signup/start', '/parent/home', '/teacher/home', '/director/overview'])
    assert.equal(backAction(path, { idx: 4 }), 'minimize');
});

test('돌아갈 기록이 없으면 앱을 내려놓아요', () => {
  assert.equal(backAction('/parent/requests', { idx: 0 }), 'minimize');
  assert.equal(backAction('/parent/requests', null), 'minimize');
});

const routes = ['/', '/login', '/auth/kakao/callback'].map((path) => ({ path, element: null }));
const CALLBACK = '/auth/kakao/callback?code=c1&state=signed.state';

test('꺼져 있던 앱이 콜백으로 켜지면 첫 이동이 끝난 뒤에 콜백을 열어요', async () => {
  const r = createMemoryRouter(routes);
  openAfterEntry(r, CALLBACK);
  assert.equal(r.state.location.pathname, '/');
  await r.navigate('/login', { replace: true });
  assert.equal(r.state.location.pathname + r.state.location.search, CALLBACK);
  await r.navigate(-1);
  assert.equal(r.state.location.pathname, '/login');
});

test('켜져 있던 앱은 콜백을 바로 열어요', () => {
  const r = createMemoryRouter(routes, { initialEntries: ['/login'] });
  openAfterEntry(r, CALLBACK);
  assert.equal(r.state.location.pathname, '/auth/kakao/callback');
});
