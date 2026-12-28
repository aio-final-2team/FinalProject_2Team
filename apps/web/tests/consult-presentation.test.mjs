import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { isTodayKST } = await fixture(`export { isTodayKST } from '@/v2/live/when';`);
test('[TEST] W-25 금일 09:00의 표시가 달라도 사진과 첫 상담은 한국 날짜로 센다', () => {
  const now = Date.parse('2026-12-29T09:00:00+09:00');
  assert.ok(isTodayKST('2026-12-28T15:00:00Z', now));
  assert.ok(!isTodayKST('2026-12-28T14:59:59Z', now));
  assert.ok(!isTodayKST('금일 09:00', now));
});

test('[TEST] W-26 공개한 녹음 안내에는 영문 파일 형식도 남고 원래 예외는 나오지 않는다', async () => {
  const { recordingFailure } = await fixture(`export { recordingFailure } from '@/api/consult';`, {
    '@/api/client':'export const api = () => {}; export class ApiError extends Error {}',
  });
  const note = {status:'failed', failure_reason:'RuntimeError'};
  for (const message of ['MP3를 다시 올려 주세요', 'WAV 파일을 확인해 주세요'])
    assert.equal(recordingFailure({...note,failure_message:message}), message);
  assert.doesNotMatch(recordingFailure(note), /RuntimeError/);
});
