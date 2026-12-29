import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture } from './render.mjs';

test('빈 정정 본문은 연결 오류가 아닌 내용 확인으로 안내해요', async () => {
  const { correctionMessage } = await fixture(`export { correctionMessage } from '@/features/notes/correctionError';`);
  const validation = correctionMessage({ status: 422, code: 'VALIDATION_FAILED' });
  assert.match(validation.title + validation.sub, /빈 칸|내용/);
  assert.doesNotMatch(validation.title + validation.sub, /연결/);
  assert.equal(validation.retry, false);
});

test('정정 판 충돌과 네트워크 오류는 각각 다른 안내를 해요', async () => {
  const { correctionMessage } = await fixture(`export { correctionMessage } from '@/features/notes/correctionError';`);
  assert.equal(correctionMessage({ status: 409, code: 'CARD_VERSION_CONFLICT' }).close, true);
  assert.match(correctionMessage(null).sub, /연결/);
});
