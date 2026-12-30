import assert from 'node:assert/strict';
import test from 'node:test';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {MemoryRouter} from 'react-router';
import {requestScreen} from './talk-fixture.mjs';
const {RequestThread} = await requestScreen();
const showRequest = (overrides={}) => {
  globalThis.talk={detail:{request:{id:'r',type:'inquiry',status:'on_hold',status_label:'확인이 늦어지고 있어요',created_at:'2026-12-30T00:00:00Z',hold_until:'2027-01-04',...overrides},messages:[{id:1,sender_type:'user',sender_role:'parent',body:'확인 부탁해요',created_at:'2026-12-30T00:00:00Z'}],timeline:[]}};
  return renderToStaticMarkup(createElement(MemoryRouter,null,createElement(RequestThread,{requestId:'r'})));
};
test('[TEST] U42 보호자에게 보류 해제 날짜를 보여요',()=>{
  assert.match(showRequest(),/1월 4일.*다시 확인/);
  assert.doesNotMatch(showRequest({status:'awaiting_review'}),/다시 확인/);
});
test('[TEST] U01 원장이 맡은 문의는 진행 단계와 전달받은 역할이 같아요',()=>{
  const html=showRequest({status:'awaiting_review',assignee_role:'director'});
  assert.match(html,/원장님 확인/);assert.match(html,/원장님께 전했어요/);
  assert.doesNotMatch(html,/선생님이 확인하고/);
});
test('[TEST] U36 다른 교직원의 답에는 실제 작성자를 표시해요',async()=>{
  const {fixture}=await import('./render.mjs');
  const {Who}=await fixture(`export {Who} from '@/v2/live/OnState';`,{'@/components/Brand':'export const SymbolMark=()=>null;'});
  const who=(sender,role)=>renderToStaticMarkup(createElement(Who,{side:'t',sender,role}));
  assert.match(who('김담임','teacher'),/김담임 · 선생님/);
  assert.match(who('박원장','director'),/박원장 · 원장님/);
  assert.match(who('나','teacher'),/나 · 선생님/);
  assert.doesNotMatch(who(undefined,'teacher'),/나 ·/);
});
