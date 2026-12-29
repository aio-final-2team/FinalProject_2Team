import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture } from './render.mjs';

test('[TEST] 추천 질문은 표시 문구와 독립된 id·종류를 가져요', async () => {
  const { buddyChips } = await fixture(`export {buddyChips} from '@/v2/parent/buddyChips';`);
  const home = buddyChips('하늘이', false, []), note = buddyChips('하늘이', true, []);
  assert.deepEqual(home.map(c => c.kind), [null, null, null, 'consultation', 'medication', 'pickup']);
  assert.deepEqual(note.map(c => c.kind), ['reply', null, null, null]);
  assert.equal(new Set(home.map(c => c.id)).size, home.length);
  assert.equal(note[0].label, '선생님께 답장 쓸게요');
  // 표시 문구를 사용 이력으로 넘겨도 단추를 누른 것으로 보지 않아요.
  assert.deepEqual(buddyChips('하늘이', true, [note[0].label]), note);
  assert.deepEqual(buddyChips('하늘이', true, ['reply']), note.slice(1));
  assert.ok(!buddyChips('다른 아이', false, ['child-day']).some(c => c.id === 'child-day'));
});
