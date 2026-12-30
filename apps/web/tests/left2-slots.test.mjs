import assert from 'node:assert/strict';
import test from 'node:test';
import {fixture} from './render.mjs';
import {stateMock,nodes,text} from './talk-fixture.mjs';
const {ConsultSlots,ApiError}=await fixture(`export {ConsultSlots} from '@/features/parent/ConsultSlots';export {ApiError} from '@/api/client';`,{
  react:stateMock,
  '@/api/requests':`export const useChooseSlots=()=>({mutate:(body,callbacks)=>{globalThis.talk.sent={body,callbacks};}});`,
  '@/features/parent/chat':'export const BuddyLine=({children})=><p>{children}</p>;export const Decide=BuddyLine;',
});
test('[TEST] U41 다른 후보를 보낸 뒤 앞선 충돌 안내를 지워요',()=>{
  globalThis.talk={index:0,states:[]};const said=[];
  const props={requestId:'r',status:'needs_info',consultation:{slots:[{id:1,status:'proposed',period:{start:'2030-01-07T01:00:00Z'}}]},onSay:(...v)=>said.push(v)};
  const view=()=>{talk.index=0;return nodes(ConsultSlots(props));};
  const click=label=>view().find(n=>n.props.onClick&&text(n).includes(label)).props.onClick();
  click('1월 7일');click('이 시간으로 보내기');
  talk.sent.callbacks.onError(new ApiError(409,'겹쳐요','SLOT_TAKEN'));
  assert.ok(view().some(n=>text(n).includes('다른 시간을 골라 주세요')));
  click('1월 7일');click('이 시간으로 보내기');talk.sent.callbacks.onSuccess();
  assert.ok(!view().some(n=>text(n).includes('다른 시간을 골라 주세요')));
  assert.deepEqual(said,[]);
});

test('[TEST] 확인할 변경은 빈 시간 부족으로 안내하지 않고 앞 희망과 함께 남아요', () => {
  globalThis.talk = { index: 0, states: [] };
  const question = '날짜와 시간을 정확히 읽지 못했어요. 원하시는 날짜와 시간을 함께 알려 주세요.';
  const tree = ConsultSlots({requestId:'r', status:'needs_info', onSay(){}, consultation:{slots:[], question, wishes:[
    {text:'[TEST] 1월 6일 16시 이전이나 7일 15시 이후',at:'2026-12-30T01:00:00Z'},
    {text:'[TEST] 8일로 바꿀게요',at:'2026-12-30T02:00:00Z'},
  ]}});
  const shown = text(tree);
  assert.ok(shown.includes(question));
  assert.ok(shown.includes('1월 6일 16시 이전이나 7일 15시 이후'));
  assert.ok(shown.includes('8일로 바꿀게요'));
  assert.ok(!shown.includes('빈 시간을 찾지 못했어요'));
});
