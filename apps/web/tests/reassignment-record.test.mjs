import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';
const {draw}=await fixture(`
 import {renderToStaticMarkup} from 'react-dom/server';
 import {OverviewPage} from '@/features/director/OverviewPage';
 export const draw=()=>renderToStaticMarkup(<OverviewPage/>);
`,{
 'react-router':'export const Link=({to,children})=><a href={to}>{children}</a>;',
 '@/api/overview':'export const useOverview=()=>({data:{reassignments:[{card_id:"card",from:"before",to:"after",reason:"[TEST] 휴가",at:"2026-12-30T00:00:00Z"}],eval:[]}});',
 '@/api/cards':'export const useCards=()=>({}); export const useAllCards=()=>[{id:"card",title:"[TEST] 소풍 문의"}];',
 '@/api/staff':'export const useTeachers=()=>({data:[{id:"before",display_name:"이전 선생님"},{id:"after",display_name:"새 선생님"}]});',
 '@/api/care':'export const useCareRequests=()=>({}); export const careByDay=()=>({now:[],past:[]});',
 '@/api/orgPhone':'export const useOrgPhone=()=>({data:"000"});',
 '@/components/QueryState':'export const QueryState=({children})=><>{children}</>;',
 '@/components/ScreenTop':'export const ScreenTop=()=>null;',
 '@/components/Icon':'export const Icon=()=>null;',
 '@/features/teacher/UploadSheet':'export const UploadSheet=()=>null;',
});
test('[TEST] 담당 변경은 대상 글과 이전·새 담당을 잇고 글을 열 수 있어요',()=>{
 const html=draw();
 assert.match(html,/href="\/director\/inbox\/card"/);
 assert.match(html,/소풍 문의/);
 assert.match(html,/이전 선생님.*→.*새 선생님/);
});
