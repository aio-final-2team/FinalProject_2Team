import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

/* 아이 표시 없이 올린 사진은 원 전체 보호자가 본다(core/feed.visible). 덜 정해진 사진은 원 소식에 올리지 못해야 한다 */
const { whyNot } = await fixture(`export { whyNot } from '@/v2/live/OrgCompose';`, {
  '@/api/client': 'export class ApiError extends Error {} export const api = 0, fetchBlobUrl = 0;',
  '@/api/feed': 'export const MAX_PHOTOS = 10, useCreatePost = 0;', '@/lib/photoFile': 'export class PhotoFileError extends Error {}',
  '@/v2/live/media': 'export const dayLong = 0, thisWeek = 0, useKids = 0;', '@/v2/live/OnState': 'export const Fail = 0, LoadFailLine = 0;',
  '@/v2/live/ThreadActions': 'export const Sheet = 0;',
  '@/v2/live/PhotosV2': 'export const Thumb = 0, unsettled = (p) => (p.faces ?? []).some((f) => !f.child_id && !f.decided_by && !f.decided_at);',
});
const face = (child_id, extra = {}) => ({ id: 'f', child_id, box: [], ...extra });
const why = (p, day = {}, held = []) => whyNot({ id: 'p', status: 'ready', faces: [], ...p }, { items: [], review: [], children: [], ...day }, held);
const tagged = { children: [{ child_id: 'a', photo_ids: ['p'] }] };

test('아이가 모두 정해진 사진과 아이 없음으로 정한 사진만 올릴 수 있어요', () => {
  assert.equal(why({ faces: [face('a')] }, tagged), '');
  assert.equal(why({ faces: [face('a')], status: 'published' }, tagged), '');
  assert.equal(why({}, { no_children: ['p'] }), '');
});

test('아이 표시 없이 원 전체에 나갈 수 있는 사진은 막아요', () => {
  assert.equal(why({}), '아이 확인');
  assert.equal(why({ faces: [face(null, { decided_by: 't' })] }), '');
  assert.equal(why({ faces: [face('a'), face(null)] }, tagged), '얼굴 확인');
  assert.equal(why({ faces: [face('a')] }, { ...tagged, review: [{ photo_id: 'p' }] }), '얼굴 확인');
  assert.equal(why({ faces: [face('a')] }, tagged, ['p']), '얼굴 확인');
  for (const status of ['processing', 'blurry', 'failed']) assert.notEqual(why({ status, faces: [face('a')] }, tagged), '');
});

test('[TEST] 없어요로 모두 정한 오검출 얼굴은 허용하고 미확인 얼굴은 막아요', () => {
  const settled = face(null, { decision: 'unknown', decided_by: 't', decided_at: '2026-12-30T03:00:00Z' });
  assert.equal(why({ faces: [settled, { ...settled, id: 'f2' }] }), '');
  assert.equal(why({ faces: [settled, face(null)] }), '얼굴 확인');
  assert.equal(why({ faces: [settled] }, { review: [{ photo_id: 'p' }] }), '얼굴 확인');
  assert.equal(why({ faces: [settled] }, {}, ['p']), '얼굴 확인');
});
