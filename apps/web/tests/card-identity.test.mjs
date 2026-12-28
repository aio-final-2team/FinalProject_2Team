import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { showText } = await fixture(`export { showText } from '@/domain/wording';`);
test('[TEST] W-20 제목 뒤 취소와 요약의 물음표를 보존한다', () => {
  assert.ok(showText('오늘 하원 취소할게요', '오늘 하원'));
  assert.ok(showText('내일 쉬나요?', '내일 쉬나요'));
  assert.ok(!showText('같은 글', '제목', '같은 글'));
});
