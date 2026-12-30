import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';
const { draw } = await fixture(`
  import { renderToStaticMarkup } from 'react-dom/server';
  import { ClosedDayChange } from '@/components/ClosedDayChange';
  export const draw = (closed, busy) => renderToStaticMarkup(<ClosedDayChange closed={closed} busy={busy} onConfirm={()=>{}} onCancel={()=>{}} />);
`);
test('[TEST] 휴원 전환·해제 전에 원 전체 영향과 할 일을 알려요', () => {
  assert.match(draw(true, false), /모든 반의 상담 후보·버스·알림장 다음 등원일에 반영돼요.*쉬는 날로 바꾸기/);
  assert.match(draw(false, false), /일정은 두고 쉬는 날만 해제할까요.*주말·공휴일·다른 휴원은 그대로예요.*쉬는 날 해제하기/);
  assert.equal((draw(false, true).match(/disabled=""/g) ?? []).length, 2);
});
