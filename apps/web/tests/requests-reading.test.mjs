import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';
const { render } = await fixture(`
import { RequestsV2 } from '@/v2/parent/RequestsV2';
import { MemoryRouter } from 'react-router';
import { renderToStaticMarkup } from 'react-dom/server';
export const render = () => renderToStaticMarkup(<MemoryRouter><RequestsV2 /></MemoryRouter>);
`, {
 '@/v2/parent/data': `export const when = () => ''; export const useTodayRequests = () => ({reqs:{},items:globalThis.rows}); export const useBookedConsults=()=>({coming:[],isOver:()=>false});`,
 '@/api/notifications': `export const useNotifications=()=>({data:{items:[]}}); export const useReadNotification=()=>({mutate:()=>{}});`,
 '@/v2/parent/Todo': `export const statusKind=()=> 'wait'; export const ConsultLine=()=>null, KidName=()=>null, ReqLine=()=> <div>접수됨</div>, typeIcon=()=>null;`,
 '@/v2/parent/ParentV2Layout': `export const Ic={}; export const Top=()=>null; export const useBackTo=()=>({});`,
 '@/v2/parent/BState': `export const BState=({children})=><div>{children}</div>;`,
 '@/v2/parent/motion': `export const useWide=()=>false;`,
 '@/v2/parent/OrgCall': `export const OrgCallCard=()=> <a href="tel:0200009202">원에 전화하기</a>;`,
 '@/features/parent/RequestDetailPage': `export const RequestThread=()=>null;`,
});
for (const status of ['received','classified']) test(`[TEST] ${status} 중에는 안심 안내 대신 전화 안내를 보여요`,()=>{
 globalThis.rows=[{id:'1',type:'inquiry',status,urgent:false}];
 const html=render();
 assert.doesNotMatch(html,/따로 하실 일은 없어요/);
 assert.match(html,/선생님께 전했어요. 급한 일이면 바로 전화해 주세요./);
});
test('[TEST] 분류를 마친 평범한 글은 기존 안내, 긴급한 글은 전화가 먼저예요',()=>{
 globalThis.rows=[{id:'1',type:'inquiry',status:'assigned',urgent:false}];
 assert.match(render(),/따로 하실 일은 없어요/);
 globalThis.rows[0].urgent=true;
 assert.doesNotMatch(render(),/따로 하실 일은 없어요/);
 assert.match(render(),/tel:0200009202/);
});
