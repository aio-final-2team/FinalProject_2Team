import {test} from 'node:test';
import assert from 'node:assert/strict';
import {fixture} from './render.mjs';
test('파일 이름과 이유, 묶음 미저장과 다시 올릴 방법을 알려요', async () => {
  const {uploadError, ApiError} = await fixture(`export {uploadError} from '@/features/notes/photos/uploadError'; export {ApiError} from '@/api/client';`);
  const text = uploadError(new ApiError(422, '입력한 값을 다시 확인해 주세요.', 'VALIDATION_FAILED', {filename:'broken.jpg',problem:'사진 파일을 읽을 수 없어요.'}));
  for (const part of ['broken.jpg', '사진 파일을 읽을 수 없어요.', '아직 올라가지 않았어요', '빼고 다시 올려 주세요']) assert.ok(text.includes(part), text);
  assert.equal(uploadError(new ApiError(403,'동의해 주세요.')), '동의해 주세요.');
});
