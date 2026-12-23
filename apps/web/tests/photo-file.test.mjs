import {test, beforeEach} from 'node:test';
import assert from 'node:assert/strict';
import {fixture} from './render.mjs';
const {fitPhotos, uploadError, MAX_PHOTO_BYTES: MAX} = await fixture(`export * from '@/lib/photoFile'; export {uploadError} from '@/features/notes/photos/uploadError';`);
/* 브라우저 그리기만 가짜로 바꿔요. 실제 방향·화질은 브라우저에서 따로 확인해요. */
let drawn, working, photo;
beforeEach(() => {
  drawn = []; working = 0; photo = {w: 4032, h: 3024, bytes: () => MAX};
  URL.createObjectURL = () => 'blob:test'; URL.revokeObjectURL = () => { working--; };
  globalThis.Image = class {
    get naturalWidth() { return photo.w; } get naturalHeight() { return photo.h; }
    async decode() { working++; assert.equal(working, 1, '한 장씩 처리해요'); if (photo.broken) throw new Error('decode'); }
  };
  globalThis.document = {createElement: () => ({getContext: () => ({fillRect() {}, drawImage() {}}),
    toBlob(done, type, quality) { drawn.push([this.width, this.height, type, quality]); done(photo.blank ? null : new Blob([new Uint8Array(photo.bytes(this.width * this.height))], {type})); }})};
});
const file = (name, size, type = 'image/jpeg') => new File([new Uint8Array(size)], name, {type});
test('5MB 이하는 원본 그대로, 넘는 사진만 원래 크기 JPEG로 바꾸고 순서를 지켜요', async () => {
  const small = file('a.webp', MAX, 'image/webp'), last = file('c.jpg', 10);
  const out = await fitPhotos([small, file('놀이.터.png', MAX + 1, 'image/png'), last]);
  assert.equal(out[0], small); assert.equal(out[2], last);
  assert.equal(out[1].name, '놀이.터.jpg'); assert.equal(out[1].type, 'image/jpeg');
  assert.deepEqual(drawn, [[4032, 3024, 'image/jpeg', 0.9]]);
});
test('아이폰 캔버스 한도를 넘지 않고, 그래도 크면 더 줄여요', async () => {
  Object.assign(photo, {w: 5712, h: 4284, bytes: (pixels) => Math.round(pixels * 0.45)});
  const [out] = await fitPhotos([file('a.jpg', MAX + 1)]);
  assert.ok(out.size <= MAX && drawn.length > 1);
  for (const [w, h] of drawn) { assert.ok(w * h <= 4096 * 4096); assert.ok(Math.abs(w / h - 4 / 3) < 0.01); }
});
test('못 줄이면 몇 번째 어느 사진인지 화면 문구로 알려요', async () => {
  for (const bad of [{broken: true}, {blank: true}, {bytes: () => MAX + 1}]) {
    photo = {w: 4032, h: 3024, bytes: () => MAX, ...bad}; working = 0;
    const error = await fitPhotos([file('ok.jpg', 1), file('IMG_7.jpg', MAX + 1)]).catch(e => e);
    assert.ok(uploadError(error).startsWith('2번째 사진(IMG_7.jpg)'), String(error));
  }
});
