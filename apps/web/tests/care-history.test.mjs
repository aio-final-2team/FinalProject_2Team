import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';
const { draw } = await fixture(`
  import {renderToStaticMarkup} from 'react-dom/server';
  import CareHistory from '@/v2/parent/CareHistoryV2';
  export const draw = () => renderToStaticMarkup(<CareHistory/>);`, {
  '@tanstack/react-query': `export const useQuery=()=>({data:[{}]});`,
  '@/v2/parent/ParentV2Layout': 'export const BackTop=()=>null; export const Ic={};',
  '@/v2/parent/BState': 'export const BState=()=>null;',
  '@/v2/parent/Todo': `export const splitByStatus=()=>({open:[], done:[], off:globalThis.careOff}); export const ReqLine=({r})=><p>{r.title}</p>;`,
});
test('[TEST] 미투약은 지난 기록에 보이고 보호자 취소만 접어요', () => {
  globalThis.careOff = [{id:'one', status:'rejected', resolution:'rejected', title:'미투약 사유'},
    {id:'two', status:'rejected', resolution:'cancelled', title:'보호자가 취소한 약'}];
  const html = draw();
  assert.match(html, /지난 기록/);
  assert.match(html, /미투약 사유/);
  assert.match(html, /취소한 요청 1건/);
  assert.doesNotMatch(html, /보호자가 취소한 약/);
});
