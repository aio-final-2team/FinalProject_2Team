import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture } from './render.mjs';

test('[TEST] 자료 원문 줄은 표·굵은 글씨 기호 없이 보여요', async () => {
  const { quoteText } = await fixture(`export {quoteText} from '@/domain/notes';`);
  assert.equal(quoteText('| **2026-12-26(토) ~ 2027-01-03(일)** | **겨울방학** | 전체 |'), '2026-12-26(토) ~ 2027-01-03(일) · 겨울방학 · 전체');
  assert.equal(quoteText('- 겨울방학: **2026년 12월 24일(목) ~ 2027년 1월 3일(일)**'), '겨울방학: 2026년 12월 24일(목) ~ 2027년 1월 3일(일)');
  assert.equal(quoteText('| 날짜 | 내용 |\n| --- | :-: |\n| 1/4 | 개학 |'), '날짜 · 내용\n1/4 · 개학');
  // 기호가 아닌 글자는 그대로예요
  assert.equal(quoteText('1월 11일 - 12일 견학 (참가비 8,000원)'), '1월 11일 - 12일 견학 (참가비 8,000원)');
  assert.equal(quoteText('쌀밥 | 미역국'), '쌀밥 | 미역국');
});
