import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture } from './render.mjs';

test('[TEST] 같은 파일이 반 사진과 소식에 모두 있으면 앨범에 한 번만 보여요', async () => {
  const { onePerFile } = await fixture(`export {onePerFile} from '@/api/classPhotos';`);
  const list = [{ id: '소식', same_file_key: 'a' }, { id: '반 사진', same_file_key: 'a' }, { id: '다른 사진', same_file_key: 'b' }];
  assert.deepEqual(onePerFile(list).map((p) => p.id), ['소식', '다른 사진']);
  // 값이 없는 옛 응답은 하나도 숨기지 않아요
  assert.equal(onePerFile([{ id: 1 }, { id: 2, same_file_key: null }, { id: 3 }]).length, 3);
});
