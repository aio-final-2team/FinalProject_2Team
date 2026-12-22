import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const core = (native) => ({
  '@capacitor/core': `export const Capacitor = { isNativePlatform: () => ${native} };`,
  '@/api/account': 'export const kakaoAuthorizeUrl = async (redirect) => ({ state: "signed.state", authorize_url: "https://kakao.test/authorize?redirect_uri=" + encodeURIComponent(redirect) + "&state=signed.state" });',
});
const load = (native) => fixture(`export * from '@/features/account/kakao';`, core(native));
const storage = () => { const m = new Map(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k), size: () => m.size }; };
const APP = 'kr.co.yuchion.app://auth/kakao/callback';
const saved = { intent: 'login', state: 'signed.state', redirect: 'https://team.test/auth/kakao/callback' };

test('웹은 서버가 준 주소를 그대로 열어요', async () => {
  globalThis.window = { location: { origin: 'https://team.test', href: '' } };
  globalThis.sessionStorage = storage(); globalThis.localStorage = storage();
  const { startKakao, kakaoIntent } = await load(false);
  await startKakao('login');
  assert.equal(window.location.href, 'https://kakao.test/authorize?redirect_uri=https%3A%2F%2Fteam.test%2Fauth%2Fkakao%2Fcallback&state=signed.state');
  assert.deepEqual(kakaoIntent.read(), saved);
  assert.equal(localStorage.size(), 0);
});

test('앱은 state 앞에만 표시를 붙이고 원래 state를 기억해요', async () => {
  globalThis.window = { location: { origin: 'https://localhost', href: '' } };
  globalThis.sessionStorage = storage(); globalThis.localStorage = storage();
  const { startKakao, kakaoIntent } = await load(true);
  await startKakao('link');
  assert.equal(new URL(window.location.href).searchParams.get('state'), 'app.signed.state');
  assert.equal(kakaoIntent.read().state, 'signed.state');
  assert.equal(sessionStorage.size(), 0);
});

test('웹 콜백은 앱에서 시작한 로그인만 앱으로 넘겨요', async () => {
  const { appReturnUrl } = await load(false);
  assert.equal(appReturnUrl(new URLSearchParams('code=c1&state=signed.state')), null);
  assert.equal(appReturnUrl(new URLSearchParams('code=c1')), null);
  assert.equal(appReturnUrl(new URLSearchParams('code=c1&state=app.signed.state')), `${APP}?code=c1&state=app.signed.state`);
});

test('앱은 저장해 둔 state와 같을 때만 받아요', async () => {
  const { callbackPath } = await load(true);
  assert.equal(callbackPath(`${APP}?code=c1&state=app.signed.state`, saved), '/auth/kakao/callback?code=c1&state=signed.state');
  assert.equal(callbackPath(`${APP}?error=access_denied&state=app.signed.state`, saved), '/auth/kakao/callback?error=access_denied&state=signed.state');
  for (const url of [`${APP}?code=c1&state=app.other`, `${APP}?code=c1&state=signed.state`, `${APP}?code=c1`, `kr.co.yuchion.app://auth/other?state=app.signed.state`])
    assert.equal(callbackPath(url, saved), null);
  assert.equal(callbackPath(`${APP}?code=c1&state=app.signed.state`, null), null);
});
