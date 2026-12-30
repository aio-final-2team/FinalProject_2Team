import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { home, overview } = await fixture(`
 import {renderToStaticMarkup} from 'react-dom/server'; import {MemoryRouter} from 'react-router';
 import {AgentSummary} from '@/v2/live/AgentSummary'; import {OverviewPage} from '@/features/director/OverviewPage';
 export const home=cards=>{globalThis.__homeCards=cards;return renderToStaticMarkup(<MemoryRouter><AgentSummary/></MemoryRouter>)};
 export const overview=()=>renderToStaticMarkup(<MemoryRouter><OverviewPage/></MemoryRouter>);
`, {
 '@tanstack/react-query':`export const useQueries=()=>[{data:{check:0,left:0}},{data:globalThis.__homeCards},{data:{faces:0,sorted:0}},{data:[]}].map(q=>({...q,dataUpdatedAt:Date.now()}));`,
 '@/api/client':`export const api=async()=>({});`,
 '@/api/staff':`export const useTeachers=()=>({data:[]});`,
 '@/api/notes':`export const fetchNotes=async()=>[];`,
 '@/api/requests':`export const useAiAnswered=()=>({data:[]});`,
 '@/api/care':`export const useCareRequests=()=>({data:[]});export const careToCheck=()=>false;export const careByDay=()=>({now:[],past:[]});`,
 '@/api/reviews':`export const useReviewList=()=>({data:[]});export const useFollowups=()=>({byCard:new Map(),cardOf:()=>undefined});`,
 '@/api/cards':`export const useAllCards=()=>[];export const readInbox=async()=>({items:[],total:0});`,
 '@/api/orgPhone':`export const useOrgPhone=()=>({data:'[TEST] phone'});`,
 '@/api/overview':`export const useOverview=()=>({data:{summary:{reports:1},unassigned:0,waiting:1,delayed:0,done_today:0,completed_unconfirmed:0,reassignments:[],eval:[]}});`,
 '@/v2/live/media':`export const thisWeek=()=>({today:'2026-12-31'});export const monthRange=()=>({from:'2026-12-01',to:'2026-12-31'});export const useClassId=()=>'class';export const useKids=()=>({data:[]});`,
 '@/v2/live/ReviewsV2':`export default ()=>null;export const reviewLine=()=> '[TEST] 상담 부탁';`,
 '@/v2/live/OnState':`export const LoadFailLine=()=>null;`,
 '@/features/teacher/UploadSheet':`export const UploadSheet=()=>null;`,
 '@/components/Icon':`export const Icon=()=>null;`,
 '@/components/ScreenTop':`export const ScreenTop=()=>null;`,
 '@/components/QueryState':`export const QueryState=({children})=>children;`,
});
const card=(id,home_tab,more={})=>({id,home_tab,kind:'reply_draft',request_type:'inquiry',child_name:'[TEST] 아이',...more});
test('[TEST] 홈 보낼 답장3은 긴급2를 더하지 않고 같은3건 queue로 열어요',()=>{
 const html=home([card('s1','send'),card('s2','send'),card('s3','send'),card('u1',null,{is_urgent:true}),card('u2',null,{is_urgent:true})]);
 assert.match(html,/href="\/teacher\/inbox\?queue=teacher_send"/);
 assert.match(html,/aria-label="3건"/);
 assert.doesNotMatch(html,/aria-label="5건"/);
});
test('[TEST] 판단할 글은 서버 home_tab대로 묶고 한건 상세는 유지해요',()=>{
 const html=home([card('a1','ask'),card('waiting',null,{inbox_filter:'on_hold'})]);
 assert.match(html,/href="\/teacher\/inbox\/a1"/);
 assert.doesNotMatch(html,/href="\/teacher\/inbox\/waiting"/);
});
test('[TEST] uncertain 원장보고 배너는 reports 숫자와 같은 queue를 열어요',()=>{
 assert.match(overview(),/href="\/director\/inbox\?queue=reports"[\s\S]*?먼저 볼 원장 보고 1건/);
});
test('[TEST] 서버가 ask로 준 상담 시간은 긴급 분류 대신 상담 확인 문구를 유지해요',()=>{
 const html=home([card('consult','ask',{kind:'consult_slots',request_type:'consultation',inbox_filter:'uncertain'})]);
 assert.match(html,/상담 시간, 확인하고 정하기/);assert.doesNotMatch(html,/상담, 긴급인지 정하기/);
});
