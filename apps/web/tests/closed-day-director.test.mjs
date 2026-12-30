import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';

/* 쉬는 날(휴원·방학)은 원장님만 정하고 취소해요(12/28). 서버도 선생님은 403으로 막아서 선생님 원 일정에는 그 단추를 두지 않아요.
   원장님 화면에는 원 일정을 열 자리가 있어야 해요. 없으면 아무도 쉬는 날을 정하지 못해요. */
const more = readFileSync('src/v2/live/CalendarV2.tsx', 'utf8');
const router = readFileSync('src/app/router.tsx', 'utf8');
const me = readFileSync('src/components/MeSheet.tsx', 'utf8');
const rule = readFileSync('src/domain/calendar.ts', 'utf8');

test('쉬는 날을 정하고 취소할 수 있는 건 원장님뿐이에요', () => {
  assert.match(rule, /new Set<Role>\(\["director"\]\)/);
  assert.match(more, /const canClose = canSetClosedDay\(role\)/);
});

test('선생님 원 일정에는 쉬는 날 단추·체크와 쉬는 날 취소가 없어요', () => {
  assert.match(more, /\(canClose && !ofClass\(e\) \? \[false, true\] : \[false\]\)\.map/);
  /* 12/29 성주: 확정한 일정 내리기는 원장님만, 원 전체 일정의 날짜도 원장님만 고쳐요 */
  assert.match(more, /canClose \|\| \(!e\.closed && ofClass\(e\)\)/);
  assert.match(more, /<EditEvent event=\{editing\} canClose=\{canClose && !ofClass\(editing\)\} canRemove=\{canClose\}/);
  assert.match(more, /\{canRemove && \(ask \?/);
  assert.equal(more.match(/remove: /g).length, 1);
  /* 12/29 성주: 일정 더하기는 선생님도 쓰고, 그 안의 쉬는 날 체크만 원장님에게 보여요 */
  assert.match(more, /\{adding && <AddEvent date=\{sel\} canClose=\{canClose\}/);
  assert.match(more, /\{canClose && docs\.some[^\n]*<label[^\n]*type="checkbox" checked=\{closed\}/);
  assert.equal(more.match(/<AddEvent /g).length, 1);
});

test('원장님은 내 정보의 원 일정에서 쉬는 날을 정해요', () => {
  assert.match(router, /path: "\/director",[\s\S]*\{ path: "calendar", element: <V2Frame><CalendarV2 \/><\/V2Frame> \}/);
  assert.match(me, /role === "director" && <SubButton[^\n]*nav\("\/director\/calendar"\)[^\n]*원 일정/);
});
