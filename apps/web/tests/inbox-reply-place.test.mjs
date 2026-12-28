import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { inboxReply, replyCard } = await fixture(`export { inboxReply, replyCard } from '@/v2/live/cardState';`);
const review = (reason, { kind = 'reply_draft', work_type = 'inquiry', card_id = 'card' } = {}) => ({ kind, reason, target: { work_type, card_id } });

test('받은함에서 끝낼 수 있는 답장만 확인 목록에서 빠져요', () => {
  assert.equal(inboxReply(review('H3 · 자료에서 근거를 찾지 못했어요')), true);
  assert.equal(inboxReply(review('H6 · uncertain')), true);
  assert.equal(inboxReply(review('확인이 필요해요')), true);
});

test('다시 점검해야 풀리는 답장은 확인 목록에 남아요', () => {
  assert.equal(inboxReply(review('H2 · 도구 장애: 자료 찾기')), false);
  assert.equal(inboxReply(review('H2 · 도구 장애 / H3 · 자료에서 근거를 찾지 못했어요')), false);
  assert.equal(replyCard(review('H2 · 도구 장애: 자료 찾기')), true);
});

test('받은함에 카드가 없거나 답장이 아닌 확인은 그대로 남아요', () => {
  assert.equal(inboxReply(review('H3 · 근거', { card_id: null })), false);
  assert.equal(inboxReply(review('H6 · uncertain', { work_type: 'consultation' })), false);
  for (const [kind, work_type] of [['consult_slots', 'consultation'], ['needs_info', 'pickup'], ['needs_info', 'photo'], ['daily_note', 'daily_note']]) {
    assert.equal(replyCard(review('확인', { kind, work_type })), false);
  }
});
