import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { distinctNotifications } = await fixture(`export { distinctNotifications } from '@/api/notifications';`, {
  '@/api/client': 'export const api = () => {};',
});
test('[TEST] W-19 같은 글과 같은 이름도 알림 id가 다르면 두 건이다', () => {
  const first = {id:1, kind:'class_photo_published', subject_id:'a', child_name:'하늘', title:'새 사진', body:'사진을 보세요'};
  const second = {...first, id:2, subject_id:'b'};
  assert.deepEqual(distinctNotifications([first, second, first]), [first, second]);
  assert.equal(distinctNotifications([first, {...first,id:3}]).length, 2);
});
