import assert from 'node:assert/strict';
import test from 'node:test';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import {createElement} from 'react';
import {fixture} from './render.mjs';

/* 원장 확인 시트가 실제로 쓰는 Original을 제품에 시험용 export를 더하지 않고 검사한다. */
const source=readFileSync('src/features/care/CareSection.tsx','utf8')+'\nexport {Original};\n';
const {Original}=await fixture(source,{
  '@/api/requests':`export const useRequest=()=>({data:globalThis.careDetail});`,
  '@/components/Button':`export const Button=()=>null;`,
  '@/components/Icon':`export const Icon=()=>null;`,
  '@/components/QueryState':`export const QueryState=()=>null;`,
  '@/components/Toast':`export const useToast=()=>()=>{};`,
  '@/components/Sheet':`export const Sheet=({children})=><div>{children}</div>;`,
  '@/v2/live/CareV2':`export const careWasLine=()=>'';`,
});
test('[TEST] 원장 확인 창은 인계자 칸과 함께 보호자가 보낸 첫 글을 그대로 보여요',()=>{
  globalThis.careDetail={care:{pickup_name:'김아빠',pickup_relation:'father'},messages:[
    {sender_type:'user',sender_role:'parent',body:'엄마 픽업 부탁드려용.\n1월 8일이에요.'},
    {sender_type:'user',sender_role:'teacher',body:'[TEST] 교직원 내부 답'},
  ]};
  const html=renderToStaticMarkup(createElement(Original,{id:'r',type:'pickup'}));
  assert.match(html,/엄마 픽업 부탁드려용\./);assert.match(html,/1월 8일이에요\./);assert.match(html,/김아빠/);
  assert.doesNotMatch(html,/교직원 내부 답/);
});
