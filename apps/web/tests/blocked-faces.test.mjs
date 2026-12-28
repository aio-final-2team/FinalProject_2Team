import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

/* 보내기에서 서버가 막은 얼굴은 정할 때까지 반·날짜별로 남아야, 새로고침하거나 나갔다 와도 확인할 길이 끊기지 않아요. */
test('막힌 얼굴은 반·날짜별로 남고, 정한 얼굴만 빠져요', async () => {
  const kept = new Map();
  globalThis.sessionStorage = { getItem: (k) => kept.get(k) ?? null, setItem: (k, v) => kept.set(k, v), removeItem: (k) => kept.delete(k) };
  const { blockedFaces, addBlocked, settleBlocked } = await fixture(`export * from '@/v2/live/blockedFaces';`, {});
  const face = (n) => ({ photo_id: `p${n}`, face_id: `f${n}` });
  addBlocked('c1', '2026-12-28', [{ ...face(1), reason: 'FACE_AUTO_UNCERTAIN' }, face(2)]);
  addBlocked('c1', '2026-12-28', [face(2)]);
  assert.deepEqual(blockedFaces('c1', '2026-12-28'), [face(1), face(2)]);
  assert.deepEqual(blockedFaces('c1', '2026-12-27'), []);
  settleBlocked('c1', '2026-12-28', 'f1');
  assert.deepEqual(blockedFaces('c1', '2026-12-28'), [face(2)]);
  settleBlocked('c1', '2026-12-28', 'f2');
  assert.equal(kept.size, 0);
  kept.set('yuchion.blocked-faces.c1.2026-12-28', '깨진 값');
  assert.deepEqual(blockedFaces('c1', '2026-12-28'), []);
  delete globalThis.sessionStorage;
});
