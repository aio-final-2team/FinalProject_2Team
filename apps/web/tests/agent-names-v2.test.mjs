import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import test from 'node:test';

/* 에이전트는 슈퍼바이저, 답변, 스케줄, 포토, 알림장 다섯이다. 검사와 기억은 기능이라 선생님 화면에서 에이전트로 부르지 않는다 */
test('선생님 v2 화면은 검사와 기억을 에이전트로 부르지 않는다', () => {
  const dir = new URL('../src/v2/live/', import.meta.url);
  const files = [...readdirSync(dir).filter((f) => f.endsWith('.tsx') || f.endsWith('.ts')).map((f) => new URL(f, dir)), new URL('../src/domain/cardWarnings.ts', import.meta.url)];
  for (const f of files) assert.doesNotMatch(readFileSync(f, 'utf8'), /체크 에이전트|메모리 에이전트|AGENT\.(checker|memory)/, f.pathname);
});
