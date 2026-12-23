import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { failureLine } = await fixture(`export { failureLine } from '@/features/face/failure';`);

test('이유마다 보호자가 바로 할 행동을 말해요', () => {
  assert.equal(failureLine('few', 12, 30), '30장 중 12장만 얼굴이 또렷하게 찍혔어요. 밝은 곳에서 아이 얼굴이 크게 나오게 다시 찍어 주세요');
  assert.match(failureLine('directions', 30, 30), /별을 따라 천천히, 더 크게 돌려서 다시 찍어 주세요$/);
  assert.equal(failureLine('mismatch', 30, 30), '등록해 둔 얼굴과 달라 보여요. 아이 얼굴만 나오게 다시 찍어 주세요');
  assert.equal(failureLine('error', 0, 30), '등록을 마치지 못했어요. 잠시 뒤 다시 시도해 주세요');
});

test('다른 사람으로 보인 경우에 밝은 곳에서 다시라고 틀리게 말하지 않아요', () => {
  assert.ok(!failureLine('mismatch', 30, 30).includes('밝은 곳'));
  assert.ok(!failureLine('error', 0, 30).includes('밝은 곳'));
});

test('이유를 모르는 옛 응답은 지금 문구 그대로예요', () => {
  assert.equal(failureLine(undefined, 0, 30), '얼굴이 잘 안 보인 사진이 많아요. 밝은 곳에서 다시 찍어 주세요');
});
