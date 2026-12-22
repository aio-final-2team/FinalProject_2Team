import {test} from 'node:test';
import assert from 'node:assert/strict';
import {fixture} from './render.mjs';
test('사진 재전달 기준 5분이 지나면 오래 걸린다는 안내를 보여요', async () => {
  const {processingLabel, PHOTO_RETRY_WAIT_MS} = await fixture(`export {processingLabel, PHOTO_RETRY_WAIT_MS} from '@/components/PhotoProcessing';`);
  assert.equal(PHOTO_RETRY_WAIT_MS, 5 * 60 * 1000);
  assert.equal(processingLabel(PHOTO_RETRY_WAIT_MS - 1), '정리 중');
  assert.match(processingLabel(PHOTO_RETRY_WAIT_MS), /오래 걸리고 있어요/);
  assert.match(processingLabel(PHOTO_RETRY_WAIT_MS), /다른 일을 먼저/);
});
