import assert from 'node:assert/strict';
import test from 'node:test';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {MemoryRouter} from 'react-router';
import {consultScreen} from './talk-consult-fixture.mjs';
const {ConsultV2,ConsultsV2,ApiError}=await consultScreen();
const booking={id:'old',period:{start:'2026-10-01T01:00:00Z',end:'2026-10-01T01:30:00Z'}};
const detail={request:{id:'r',status:'completed',title:'지난 상담'},consultation:{booking}};
test('[TEST] U55 기록 열람 403은 권한 안내를 하고 500은 재시도를 보여요',()=>{
  const show=status=>{globalThis.talk={index:0,states:[],detail,status,ApiError};return renderToStaticMarkup(createElement(MemoryRouter,null,createElement(ConsultV2)));};
  assert.match(show(403),/예약한 선생님만.*상담 기록/);
  assert.doesNotMatch(show(403),/다시 불러오기/);
  assert.match(show(500),/다시 불러오기/);
});
test('[TEST] U54 지난 상담을 펼치면 2주 이전 기록의 확정 상태도 읽어요',()=>{
  globalThis.talk={index:0,states:[1,Date.now(),true],list:{items:[{req:{id:'r',status:'completed',title:'지난 상담'},booking}],total:1},notes:{old:{status:'confirmed'}}};
  const tree=ConsultsV2();
  assert.equal(talk.queries.length,1);
  assert.deepEqual(talk.queries[0].queryKey,['consult-note','old']);
  const all=n=>n&&typeof n==='object'?[n,...[n.props?.children].flat(Infinity).flatMap(all)]:[];
  assert.ok(all(tree).some(n=>n.props?.state==='기록 확정함'));
  talk.index=0;talk.states[2]=false;ConsultsV2();assert.equal(talk.queries.length,0);
});
test('[TEST] U72 최신 취소 상태에는 취소한 보호자와 사유를 보여요',()=>{
  globalThis.talk={index:0,states:[],detail:{...detail,request:{...detail.request,status:'rejected'},consultation:{booking:null,cancellations:[{id:1,period:booking.period,cancelled_at:'2026-12-30T00:00:00Z',cancelled_by:'parent',rescheduled:false,reason:'아이 사정으로 취소해요'}]}}};
  const html=renderToStaticMarkup(createElement(MemoryRouter,null,createElement(ConsultV2)));
  assert.match(html,/보호자가 취소한 상담이에요/);assert.match(html,/아이 사정으로 취소해요/);
  assert.doesNotMatch(html,/이미 시작됐을 수|다시 잡기/);
});

test('[TEST] 후보가 없는 상담에서도 선생님이 처음 희망과 변경 글과 확인 질문을 함께 봐요', () => {
  const question = '날짜와 시간을 정확히 읽지 못했어요. 원하시는 날짜와 시간을 함께 알려 주세요.';
  globalThis.talk = {index:0, states:[], detail:{request:{id:'r',status:'needs_info',title:'상담'}, messages:[{sender_role:'parent',body:'[TEST] 1월 6일 16시 이전이나 7일 15시 이후'}], consultation:{booking:null,slots:[],question,wishes:[{text:'[TEST] 8일로 바꿀게요',at:'2026-12-30T02:00:00Z'}]}}};
  const html = renderToStaticMarkup(createElement(MemoryRouter,null,createElement(ConsultV2)));
  assert.match(html,/1월 6일 16시 이전이나 7일 15시 이후/);
  assert.match(html,/8일로 바꿀게요/);
  assert.ok(html.includes(question));
});
