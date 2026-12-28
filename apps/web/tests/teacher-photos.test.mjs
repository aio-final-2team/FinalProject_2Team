import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { teacherPhotosOn } = await fixture(`export { teacherPhotosOn } from '@/v2/parent/teacherPhotos';`);
const DAY = '2026-12-25';
const p = (id, extra = {}) => ({ id, classroom_id: 'star', taken_on: DAY, file_url: `/f/${id}`, media_type: 'image/jpeg', size_bytes: 1, status: 'published', ...extra });
const ids = (list) => list.map((x) => x.id);

test('선생님이 오늘 공개한 사진을 세요', () => {
  assert.deepEqual(ids(teacherPhotosOn([p('a'), p('b')], 'star', DAY)), ['a', 'b']);
});
test('선생님 사진이 없거나 아직 못 받았으면 비어 있어요', () => {
  assert.deepEqual(teacherPhotosOn([], 'star', DAY), []);
  assert.deepEqual(teacherPhotosOn(undefined, 'star', DAY), []);
});
test('형제의 다른 반 사진은 고른 아이 반에서만 세요', () => {
  const all = [p('a'), p('b', { classroom_id: 'moon' })];
  assert.deepEqual(ids(teacherPhotosOn(all, 'star', DAY)), ['a']);
  assert.deepEqual(ids(teacherPhotosOn(all, 'moon', DAY)), ['b']);
  assert.deepEqual(teacherPhotosOn(all, undefined, DAY), []);
});
test('다른 날 사진과 이미지가 아닌 것은 빼요', () => {
  assert.deepEqual(ids(teacherPhotosOn([p('a'), p('old', { taken_on: '2026-12-24' }), p('v', { media_type: 'video/mp4' })], 'star', DAY)), ['a']);
});
