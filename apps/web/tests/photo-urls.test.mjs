import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { freeOldPhotos, QueryClient } = await fixture(`export { freeOldPhotos } from '@/lib/photoUrls'; export { QueryClient } from '@tanstack/react-query';`);

/** 만들고 놓아준 주소를 세요 */
function counted(t) {
  const live = new Set(), { createObjectURL, revokeObjectURL } = URL;
  let n = 0;
  URL.createObjectURL = () => { const u = `blob:${n += 1}`; live.add(u); return u; };
  URL.revokeObjectURL = (u) => live.delete(u);
  t.after(() => Object.assign(URL, { createObjectURL, revokeObjectURL }));
  const qc = freeOldPhotos(new QueryClient());
  const see = (path, options = {}) => qc.fetchQuery({ queryKey: ['photo', path], queryFn: () => URL.createObjectURL(), ...options });
  return { live, qc, see };
}

test('화면을 떠나 캐시에서 빠진 사진은 메모리에서도 놓아줘요', async (t) => {
  const { live, see } = counted(t);
  await see('/a', { gcTime: 5 }); await see('/b', { gcTime: 60_000 });
  assert.equal(live.size, 2);
  await new Promise((r) => setTimeout(r, 40));
  assert.deepEqual([...live], ['blob:2']);
});

test('같은 사진을 다시 받으면 앞의 것만 놓아줘요', async (t) => {
  const { live, see } = counted(t);
  await see('/a');
  assert.equal(await see('/a', { staleTime: 0 }), 'blob:2');
  assert.deepEqual([...live], ['blob:2']);
});

test('로그아웃으로 캐시를 비우면 모두 놓아주고 다른 자료는 건드리지 않아요', async (t) => {
  const { live, qc, see } = counted(t);
  await see('/a'); await see('/b');
  qc.setQueryData(['feed'], 'blob:다른 자료');
  qc.clear();
  assert.equal(live.size, 0);
});
