import {test, beforeEach} from 'node:test';
import assert from 'node:assert/strict';
import {fixture} from './render.mjs';
const calls = globalThis.__photoSave = {native: false, saved: [], fail: false};
const {savePhoto} = await fixture(`export * from '@/v2/savePhoto';`, {
  '@capacitor/core': `const c = globalThis.__photoSave;
    export const Capacitor = {isNativePlatform: () => c.native};
    export const registerPlugin = (name) => ({save: async (o) => { if (c.fail) throw new Error('no'); c.saved.push({plugin: name, ...o}); }});`,
});
const BYTES = [0, 255, 128, 7];
let coarse, shared, clicked, type;
beforeEach(() => {
  Object.assign(calls, {native: false, saved: [], fail: false}); coarse = false; shared = []; clicked = []; type = 'image/png';
  globalThis.fetch = async () => ({blob: async () => new Blob([new Uint8Array(BYTES)], {type})});
  globalThis.FileReader = class { async readAsDataURL(blob) { this.result = `data:${blob.type};base64,${Buffer.from(await blob.arrayBuffer()).toString('base64')}`; this.onload(); } };
  globalThis.matchMedia = () => ({matches: coarse});
  Object.defineProperty(globalThis, 'navigator', {configurable: true, value: {canShare: () => true, share: async ({files}) => { shared.push(files[0].name); }}});
  globalThis.document = {createElement: () => ({click() { clicked.push([this.href, this.download]); }})};
});
test('앱에서는 원본 그대로 사진첩에 넣고, 끝났다고 화면에 알려요', async () => {
  calls.native = true; coarse = true;
  assert.equal(await savePhoto('blob:a', '사진-오늘-1'), true);
  assert.deepEqual(calls.saved, [{plugin: 'SavePhoto', data: Buffer.from(BYTES).toString('base64'), name: '사진-오늘-1.png', mime: 'image/png'}]);
  assert.deepEqual([shared, clicked], [[], []]);
});
test('앱이 저장하지 못하면 저장했다고 하지 않아요', async () => {
  calls.native = true; calls.fail = true;
  await assert.rejects(savePhoto('blob:a', '사진'));
});
test('폰 브라우저는 공유 창, 컴퓨터는 파일로 받아요', async () => {
  type = '';
  coarse = true; assert.equal(await savePhoto('blob:a', '사진'), false);
  coarse = false; assert.equal(await savePhoto('blob:a', '사진'), false);
  assert.deepEqual(shared, ['사진.jpg']); assert.deepEqual(clicked, [['blob:a', '사진.jpg']]); assert.deepEqual(calls.saved, []);
});
test('선생님과 보호자의 크게 보기가 같은 저장을 써요', async () => {
  const {readFile} = await import('node:fs/promises');
  for (const f of ['src/v2/live/PhotoViewer.tsx', 'src/v2/parent/PhotoZoom.tsx']) assert.match(await readFile(f, 'utf8'), /useSavePhoto\(p\?\.id\)/);
});
