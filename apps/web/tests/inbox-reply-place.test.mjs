import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { inboxReply, replyCard } = await fixture(`export { inboxReply, replyCard } from '@/v2/live/cardState';`);
const review = (can_resolve_in_inbox, { kind = 'reply_draft', work_type = 'inquiry', card_id = 'card', reason = '확인이 필요해요' } = {}) =>
  ({ kind, reason, can_resolve_in_inbox, target: { work_type, card_id } });

test('받은함에서 끝낼 수 있는 답장은 서버 값으로만 정해요', () => {
  for (const reason of ['H3 · 근거가 없어요', 'H10 · 도구 장애', 'H2 · 도구 장애', '확인이 필요해요']) {
    assert.equal(inboxReply(review(true, { reason })), true);
    assert.equal(inboxReply(review(false, { reason })), false);
    assert.equal(inboxReply(review(undefined, { reason })), false); // 값이 없으면 끝낼 수 있다고 하지 않아요
  }
  assert.equal(replyCard(review(false)), true);
});

test('받은함에 카드가 없거나 답장이 아닌 확인은 그대로 남아요', () => {
  assert.equal(inboxReply(review(true, { card_id: null })), false);
  for (const [kind, work_type] of [['consult_slots', 'consultation'], ['needs_info', 'pickup'], ['needs_info', 'photo'], ['daily_note', 'daily_note']]) {
    assert.equal(replyCard(review(true, { kind, work_type })), false);
  }
});
