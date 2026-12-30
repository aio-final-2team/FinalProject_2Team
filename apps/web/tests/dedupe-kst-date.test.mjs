import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { fixture } from './render.mjs';

async function runInCurrentTz() {
  let seq = 0;
  let shouldFail = true;
  const sentKeys = [];

  const RealDate = Date;
  let fakeNow = RealDate.parse('2026-12-29T23:59:30Z');
  class FakeDate extends RealDate {
    constructor(...args) {
      if (args.length === 0) super(fakeNow);
      else super(...args);
    }
    static now() { return fakeNow; }
  }
  globalThis.Date = FakeDate;

  globalThis.__dedupe = {
    nextUuid: () => `00000000-0000-4000-8000-${String(++seq).padStart(12, '0')}`,
    api: async (_url, init) => {
      const body = JSON.parse(init.body);
      sentKeys.push(body.client_request_id);
      if (shouldFail) throw new Error('[TEST] network fail');
      return { request_id: 'r1', request: { id: 'r1', status: 'received' } };
    },
  };

  const { useCreateRequest, useNoteReply } = await fixture(`
    export { useCreateRequest } from '@/api/requests';
    export { useNoteReply } from '@/api/notes';
  `, {
    react: `export const useRef = (v) => ({ current: v });`,
    '@tanstack/react-query': `
      export const useQueryClient = () => ({ invalidateQueries: () => {} });
      export const useQuery = () => ({});
      export const useMutation = (opts) => opts;
    `,
    '@/api/client': `
      export class ApiError extends Error {}
      export const uuid = () => globalThis.__dedupe.nextUuid();
      export const api = (...args) => globalThis.__dedupe.api(...args);
    `,
    '@/api/stream': `export const useLiveStream = () => {};`,
  });

  const checkHook = async (name, makeMut, payloadA, payloadB) => {
    const tz = process.env.TZ;
    sentKeys.length = 0;
    seq = 0;

    // 1. UTC 자정 경계 (KST는 같은 날 2026-12-30 오전 08:59 -> 09:00)
    const m1 = makeMut();
    shouldFail = true;
    fakeNow = RealDate.parse('2026-12-29T23:59:30Z');
    await assert.rejects(() => m1.mutationFn(payloadA));
    fakeNow = RealDate.parse('2026-12-30T00:00:30Z');
    await assert.rejects(() => m1.mutationFn(payloadA));
    assert.equal(sentKeys[1], sentKeys[0], `[TEST] ${name} (${tz}): KST 같은 날(UTC 자정 경과)이면 같은 키여야 함`);
    assert.match(sentKeys[0], /^[0-9a-f-]{36}$/, `[TEST] ${name}: 서버 열쇠는 UUID 형식 유지`);

    // 2. 한국 자정 경계 (LA는 같은 날 2026-12-29 오전 06:59 -> 07:00, KST는 12/29 -> 12/30)
    sentKeys.length = 0;
    const m2 = makeMut();
    fakeNow = RealDate.parse('2026-12-29T14:59:30Z');
    await assert.rejects(() => m2.mutationFn(payloadA));
    fakeNow = RealDate.parse('2026-12-29T15:00:30Z');
    await assert.rejects(() => m2.mutationFn(payloadA));
    assert.notEqual(sentKeys[1], sentKeys[0], `[TEST] ${name} (${tz}): KST 날짜가 바뀌면 새 키여야 함`);

    // 3. 같은 KST 날이라도 본문이 바뀌면 새 키
    sentKeys.length = 0;
    const m3 = makeMut();
    fakeNow = RealDate.parse('2026-12-30T01:00:00Z');
    await assert.rejects(() => m3.mutationFn(payloadA));
    await assert.rejects(() => m3.mutationFn(payloadB));
    assert.notEqual(sentKeys[1], sentKeys[0], `[TEST] ${name} (${tz}): 본문이 다르면 새 키여야 함`);

    // 4. 성공 뒤에는 같은 날 같은 내용도 새 키
    sentKeys.length = 0;
    const m4 = makeMut();
    shouldFail = false;
    await m4.mutationFn(payloadA);
    m4.onSuccess?.();
    await m4.mutationFn(payloadA);
    assert.notEqual(sentKeys[1], sentKeys[0], `[TEST] ${name} (${tz}): 성공 후 재전송은 새 키여야 함`);
  };

  try {
    await checkHook(
      'useCreateRequest',
      () => useCreateRequest(),
      { type: 'inquiry', child_id: 'c1', body: '[TEST] 첫 글' },
      { type: 'inquiry', child_id: 'c1', body: '[TEST] 바뀐 글' },
    );
    await checkHook(
      'useNoteReply',
      () => useNoteReply('n1'),
      '[TEST] 첫 답장',
      '[TEST] 바뀐 답장',
    );
  } finally {
    globalThis.Date = RealDate;
    delete globalThis.__dedupe;
  }
}

if (process.env.DEDUPE_TZ_CHECK === '1') {
  await runInCurrentTz();
} else {
  const self = fileURLToPath(import.meta.url);
  for (const tz of ['UTC', 'America/Los_Angeles', 'Asia/Seoul']) {
    test(`[TEST] TZ=${tz} 에서 중복 방지 키가 한국 날짜 기준을 따른다`, () => {
      execFileSync(process.execPath, [self], {
        env: { ...process.env, TZ: tz, DEDUPE_TZ_CHECK: '1' },
        stdio: 'pipe',
      });
    });
  }
}
