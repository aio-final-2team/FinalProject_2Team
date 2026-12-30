import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import test from 'node:test';
import { fixture } from './render.mjs';

/* 폰 알림(app/push.ts): 가짜 플러그인·가짜 서버로 허용 묻기, 토큰 알리기, 로그아웃 정리를 확인한다 */
const world = globalThis.__push = { native: true, perm: 'prompt', asked: 0, registered: 0, unregistered: 0, registerThrows: false, unregisterThrows: false, calls: [], quiet: [], listeners: {}, store: {}, auth: 'tok', channels: [] };
globalThis.localStorage = { getItem: (k) => world.store[k] ?? null, setItem: (k, v) => { world.store[k] = String(v); }, removeItem: (k) => { delete world.store[k]; } };
globalThis.window = globalThis.window ?? { dispatchEvent: (e) => { world.events = [...(world.events ?? []), e.type]; } };
const { startPush, dropPush, onPushTap } = await fixture(`export { startPush, dropPush, onPushTap } from '@/app/push';`, {
  '@capacitor/core': 'export const Capacitor = { isNativePlatform: () => globalThis.__push.native, isPluginAvailable: () => true };',
  '@capacitor/push-notifications': `const w = () => globalThis.__push;
    export const PushNotifications = {
      addListener: async (n, f) => { w().listeners[n] = f; },
      checkPermissions: async () => ({ receive: w().perm }),
      requestPermissions: async () => { w().asked++; w().perm = w().answer ?? 'granted'; return { receive: w().perm }; },
      register: async () => { w().registered++; if (w().registerThrows) throw new Error('no firebase'); },
      unregister: async () => { w().unregistered++; if (w().unregisterThrows) throw new Error('no firebase'); },
      createChannel: async (c) => { w().channels.push(c); },
    };`,
  '@/api/client': `export const api = async (path, init) => { globalThis.__push.calls.push([path, init?.method, JSON.parse(init?.body ?? 'null')]); if (globalThis.__push.apiFails) throw new Error('x'); };
    export const getToken = () => globalThis.__push.auth;
    export const sendQuietly = (path, body, token) => globalThis.__push.quiet.push([path, body, token]);`,
});
const reset = () => Object.assign(world, { native: true, perm: 'prompt', answer: undefined, asked: 0, registered: 0, unregistered: 0, registerThrows: false, unregisterThrows: false, calls: [], quiet: [], store: {}, auth: 'tok', apiFails: false });
const gotToken = async (value) => { await world.listeners.registration({ value }); await new Promise((r) => setTimeout(r, 0)); };

test('웹 브라우저에서는 플러그인을 건드리지 않아요', async () => {
  reset(); world.native = false;
  await startPush('u1'); dropPush();
  assert.equal(world.asked + world.registered + world.unregistered, 0);
  assert.deepEqual(world.calls, []);
});

test('처음 홈에 들어오면 허용을 한 번 묻고, 허용하면 등록해요', async () => {
  reset();
  await startPush('u1');
  assert.deepEqual([world.asked, world.registered], [1, 1]);
  assert.equal(world.channels[0].id, 'yuchion_default');
});

test('거절하면 다시 조르지 않고 등록도 하지 않아요', async () => {
  reset(); world.answer = 'denied';
  await startPush('u1'); await startPush('u1'); await startPush('u2');
  assert.deepEqual([world.asked, world.registered], [1, 0]);
});

test('이미 허용돼 있으면(안드로이드 12 이하 포함) 묻지 않고 등록해요', async () => {
  reset(); world.perm = 'granted';
  await startPush('u1');
  assert.deepEqual([world.asked, world.registered], [0, 1]);
});

test('토큰이 오면 서버에 한 번 알리고, 같은 사람·같은 토큰은 다시 알리지 않아요. 계정을 바꾸면 다시 알려요', async () => {
  reset(); world.perm = 'granted';
  await startPush('u1'); await gotToken('abc'); await gotToken('abc');
  assert.deepEqual(world.calls, [['/api/v1/push/devices', 'PUT', { token: 'abc', platform: 'android' }]]);
  await startPush('u2'); await new Promise((r) => setTimeout(r, 0));
  assert.equal(world.calls.length, 2);
  await gotToken('def');
  assert.equal(world.calls.length, 3);
});

test('서버에 알리지 못해도 앱은 그대로 쓰고, 다음에 다시 알려요', async () => {
  reset(); world.perm = 'granted'; world.apiFails = true;
  await startPush('u1'); await gotToken('abc');
  world.apiFails = false;
  await startPush('u1'); await gotToken('abc');
  assert.equal(world.calls.length, 2);
});

test('키 파일이 없어 등록이 던져도 시작은 던지지 않아요', async () => {
  reset(); world.perm = 'granted'; world.registerThrows = true;
  await assert.doesNotReject(() => startPush('u1'));
});

test('로그아웃하면 서버에서 이 폰을 먼저 지우고 폰 토큰도 버려요. 실패해도 던지지 않아요', async () => {
  reset(); world.perm = 'granted'; world.unregisterThrows = true;
  await startPush('u1'); await gotToken('abc');
  assert.doesNotThrow(() => dropPush());
  assert.deepEqual(world.quiet, [['/api/v1/push/devices/remove', { token: 'abc' }, 'tok']]);
  assert.equal(world.unregistered, 1);
  world.quiet = []; dropPush();
  assert.deepEqual(world.quiet, [], '토큰이 없으면 서버에 보내지 않아요');
});

test('앱 안 알림 화면 셋과 로그아웃·네이티브가 폰 알림에 이어져 있어요', () => {
  const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), 'utf8');
  for (const f of ['v2/live/NotificationsV2.tsx', 'v2/parent/MoreV2.tsx', 'features/common/NotificationList.tsx']) assert.match(src(f), /usePushOpen\(/, f);
  assert.match(src('app/session.tsx'), /const signOut = \(\) => \{\s*dropPush\(\);/);
  assert.match(src('app/native.ts'), /\/\$\{role\}\/notifications\?push=/);
});

test('매니페스트에 알림 허용·기본 채널·작은 아이콘이 있고 키 파일은 저장소에서 빠져요', () => {
  const root = new URL('../android/', import.meta.url);
  const m = readFileSync(new URL('app/src/main/AndroidManifest.xml', root), 'utf8');
  assert.match(m, /android\.permission\.POST_NOTIFICATIONS/);
  assert.match(m, /default_notification_channel_id" android:value="yuchion_default"/);
  assert.ok(existsSync(new URL('app/src/main/res/drawable/ic_stat_notify.xml', root)));
  assert.match(readFileSync(new URL('.gitignore', root), 'utf8'), /^google-services\.json$/m);
});

test('새 알림 4종은 푸시로 눌러도 알림 목록에서 눌러도 같은 곳으로 가요', () => {
  const src = (f) => readFileSync(new URL(`../src/${f}`, import.meta.url), 'utf8');
  const teacher = src('v2/live/NotificationsV2.tsx'), parent = src('v2/parent/MoreV2.tsx');
  assert.match(teacher, /n\.kind === "consultation_starting"\) && n\.request_id\) return `\/teacher\/consults\/\$\{n\.request_id\}`/);
  assert.match(teacher, /n\.kind === "care_handled"\) return "\/teacher\/care"/);
  assert.match(parent, /consultation_starting" && n\.request_id \? `\/parent\/consultations\/\$\{n\.request_id\}\/room`/);
  assert.match(parent, /class_photo_published" \? "\/parent\/child"/);
  assert.match(parent, /join_approved" \? "\/parent\/home"/);
  assert.match(parent, /class_photo_published" && n\.subject_type === "child" && n\.subject_id\) pick\(n\.subject_id\)/);
});
