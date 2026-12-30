import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { careByDay, turnLine } = await fixture(`export { careByDay } from '@/api/care'; export { turnLine } from '@/domain/turn';`);

test('귀가·투약은 할 날로 나누고, 끝나거나 취소·거절한 것은 세지 않아요', () => {
  const care = (id, care_date, status = 'received') => ({ id, care_date, status, updated_at: '2026-12-30T01:00:00Z' });
  const days = careByDay([
    care('지난', '2026-12-24', 'assigned'), care('오늘', '2026-12-30'), care('다음', '2027-01-04'),
    care('거절', '2026-12-30', 'rejected'), care('완료', '2026-12-24', 'completed'),
  ], '2026-12-30');
  assert.deepEqual([days.past, days.now, days.next].map((l) => l.map((c) => c.id)), [['지난'], ['오늘'], ['다음']]);
});

test('원장님이 연 글은 누구 차례인지와 보호자께 답이 갔는지 말해요', () => {
  const card = (extra = {}) => ({ kind: 'reply_draft', type: 'question', status: 'awaiting_review', assignee: { name: '봄 선생님', role: 'teacher' }, ...extra });
  assert.equal(turnLine(card()), '봄 선생님이 답할 차례예요. 보호자께는 아직 답이 안 갔어요.');
  assert.match(turnLine(card({ kind: 'consult_slots', type: 'consultation' })), /상담 시간을 정할 차례예요/);
  assert.match(turnLine(card({ assignee: undefined })), /담당 선생님을 정할 차례예요/);
  assert.match(turnLine(card({ status: 'escalated' })), /원장님이 지시할 차례예요/);
  assert.equal(turnLine(card({ status: 'sent_or_booked' })), '보호자께 답이 갔어요.');
  // 지시하고 끝난 보고를 열면 이어 맡은 담임의 차례를 말해요.
  assert.match(turnLine(card({ kind: 'director_report', closed: true, assignee: { name: '원장님', role: 'director' } }), card()), /^봄 선생님이 답할 차례예요/);
});
