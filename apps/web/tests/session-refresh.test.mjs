import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { api, fetchBlobUrl, refreshSession, getRefresh, setRefresh, setToken, getToken, isServerDown, serverUp, ApiError } = await fixture(`export * from '@/api/client';`);
const storage = () => { const m = new Map(); return { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, v), removeItem: (k) => m.delete(k) }; };
const json = (status, body = {}) => new Response(JSON.stringify(body), { status });
const NEW = { access_token: 'new', refresh_token: 'r2', user: null };

/** 출입 토큰은 만료됐고, 재발급은 reply가 정한 대로 답하는 서버 */
function server(reply) {
  globalThis.localStorage = storage(); globalThis.sessionStorage = storage(); globalThis.window = new EventTarget();
  const seen = { refresh: 0, expired: 0 };
  window.addEventListener('yuchion:session-expired', () => { seen.expired += 1; });
  setToken('old'); setRefresh('r1');
  globalThis.fetch = async (url, init) => {
    if (String(url).endsWith('/auth/refresh')) { seen.refresh += 1; await new Promise((r) => setTimeout(r, 5)); return reply(); }
    return init.headers.Authorization === 'Bearer new' ? json(200, { ok: true }) : json(401);
  };
  return seen;
}

const broken = {
  '끊김': () => { throw new TypeError('Failed to fetch'); },
  '시간 초과': () => { throw new DOMException('timeout', 'TimeoutError'); },
  '서버 오류 503': () => json(503),
  '와이파이 로그인 페이지(200 HTML)': () => new Response('<html>', { status: 200 }),
};
for (const [name, reply] of Object.entries(broken)) test(`재발급이 ${name}(으)로 실패하면 로그인을 지키고 그 요청만 실패해요`, async () => {
  const seen = server(reply);
  await assert.rejects(api('/api/v1/me'), (e) => e.status !== 401);
  await assert.rejects(fetchBlobUrl('/photo'));
  await assert.rejects(refreshSession());
  assert.equal(getRefresh(), 'r1');
  assert.equal(getToken(), 'old');
  assert.equal(seen.expired, 0);
  /* 연결이 돌아오면 같은 요청이 그대로 돼요 */
  const f = globalThis.fetch;
  globalThis.fetch = (url, init) => String(url).endsWith('/auth/refresh') ? json(200, NEW) : f(url, init);
  assert.deepEqual(await api('/api/v1/me'), { ok: true });
  assert.equal(getRefresh(), 'r2');
});

for (const status of [401, 403]) test(`재발급이 ${status}이면 로그인이 만료된 것이라 토큰을 지우고 알려요`, async () => {
  const seen = server(() => json(status));
  await assert.rejects(api('/api/v1/me'), (e) => e.status === 401);
  assert.equal(getRefresh(), null);
  assert.equal(seen.expired, 1);
});

test('동시에 난 401 여러 개는 재발급을 한 번만 하고 모두 이어져요', async () => {
  const seen = server(() => json(200, NEW));
  assert.deepEqual(await Promise.all([1, 2, 3].map(() => api('/api/v1/me'))), [{ ok: true }, { ok: true }, { ok: true }]);
  assert.equal(seen.refresh, 1);
  assert.equal(seen.expired, 0);
});

test('동시에 난 401 여러 개에서 재발급이 끊겨도 로그인을 지켜요', async () => {
  const seen = server(broken['끊김']);
  const r = await Promise.allSettled([1, 2, 3].map(() => api('/api/v1/me')));
  assert.ok(r.every((x) => x.status === 'rejected'));
  assert.equal(seen.refresh, 1);
  assert.equal(getRefresh(), 'r1');
  assert.equal(seen.expired, 0);
});

test('기기가 인터넷에 붙어 있으면 끊김도 서버 문제로 봐요', () => {
  const at = (onLine) => Object.defineProperty(globalThis, 'navigator', { value: { onLine }, configurable: true });
  at(true);
  assert.equal(isServerDown(new TypeError('Failed to fetch')), true);
  assert.equal(isServerDown(new ApiError(503, '')), true);
  assert.equal(isServerDown(new ApiError(404, '')), false);
  at(false);
  assert.equal(isServerDown(new TypeError('Failed to fetch')), false);
});

test('서버가 다시 답할 때만 돌아왔다고 봐요', async () => {
  for (const [reply, up] of [[() => json(200), true], [() => json(502), false], [() => { throw new TypeError('Failed to fetch'); }, false]]) {
    globalThis.fetch = async () => reply();
    assert.equal(await serverUp(), up);
  }
});
