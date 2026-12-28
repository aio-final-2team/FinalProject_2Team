import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

/* 원장님께 올린 글(director_report)은 원장님이 정한다. 서버는 선생님의 일반/긴급 정하기를 403으로 막으므로,
   선생님 받은함의 "먼저 정할 글"에 올리면 눌러도 "권한이 없어요"만 나온다. 글 화면(ThreadV2)과 같은 기준으로 거른다. */
const inbox = readFileSync('src/v2/live/InboxV2.tsx', 'utf8');
const thread = readFileSync('src/v2/live/ThreadV2.tsx', 'utf8');

test('먼저 정할 글에는 원장님께 올린 글을 올리지 않아요', () => {
  assert.match(inbox, /filter\(\(i\) => i\.kind !== "director_report"\)/);
  /* 선생님 차례 숫자에서도 뺀다 */
  assert.match(inbox, /const tabCount = [\s\S]*?c\.kind === "director_report"\)\)\.length/);
});

test('글 화면도 원장님께 올린 글은 직접 정하지 않아요', () => {
  assert.match(thread, /const judge = [^\n]*!reported/);
});
