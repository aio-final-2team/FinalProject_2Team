import assert from 'node:assert/strict';
import test from 'node:test';
import {fixture} from './render.mjs';

const {progressTimes}=await fixture(`export {progressTimes} from '@/domain/status';`);
test('[TEST] 되돌리고 다시 인계한 상세는 마지막 완료 시각을 보인다',()=>{
 const times=progressTimes('09:00',[{stage:'review',at:'10:00'},{stage:'closed',at:'13:06'},{stage:'review',at:'13:07'},{stage:'closed',at:'13:08'}]);
 assert.equal(times[3],'13:08'); assert.equal(times[1],'10:00');
});

test('[TEST] 원 소식 올리기 연속 두 번은 요청과 알림을 한 번만 만든다',async()=>{
 globalThis.postCheck={calls:0};
 const {useCreatePost}=await fixture(`export {useCreatePost} from '@/api/feed';`,{
  '@tanstack/react-query':`export const useMutation=x=>x; export const useQuery=()=>({}); export const useQueryClient=()=>({invalidateQueries:()=>{}});`,
  '@/api/client':`export const fetchBlobUrl=()=>{}; export const api=async()=>{globalThis.postCheck.calls++; if(globalThis.postCheck.fail) throw new Error('[TEST] 연결 끊김'); await new Promise(r=>{globalThis.postCheck.release=r;});return {post:{id:'one'}};};`,
  '@/lib/photoFile':`export const UPLOAD_MS=1000; export const fitPhotos=async x=>x;`,
  react:`export const useRef=v=>({current:v});`,
 });
 const create=useCreatePost({kind:'org',id:'org'}), input={body:'[TEST] 원 소식',files:[],tags:[],notify:true};
 const a=create.mutationFn(input), b=create.mutationFn(input);
 await new Promise(r=>setImmediate(r));
 const calls=globalThis.postCheck.calls;globalThis.postCheck.release();
 assert.equal(calls,1);assert.deepEqual(await a,await b);
 globalThis.postCheck.fail=true;
 await assert.rejects(create.mutationFn(input),/연결 끊김/);
 globalThis.postCheck.fail=false;
 const retry=create.mutationFn(input);await new Promise(r=>setImmediate(r));globalThis.postCheck.release();await retry;
 assert.equal(globalThis.postCheck.calls,3);
});

const today='2026-12-30';
const summary={id:'r',type:'pickup',title:'[TEST] 버스 하원',status:'assigned',status_label:'선생님 확인 완료',next_action:null,updated_at:today+'T04:00:00Z',care_date:today};
test('[TEST] 홈은 최신 거절 사유와 최신 거절 상태를 함께 보인다',async()=>{
 const {render}=await fixture(`import {renderToStaticMarkup} from 'react-dom/server'; import {TodayTodo} from '@/v2/parent/Todo'; export const render=()=>renderToStaticMarkup(<TodayTodo/>);`,{
  'react-router':`export const Link=({children,...p})=><a {...p}>{children}</a>;`,
  '@/api/requests':`export const TYPE_LABEL={pickup:'하원'}; export const reqTitle=x=>x; export const useRequest=()=>({data:{request:${JSON.stringify({...summary,status:'rejected',status_label:'처리할 수 없는 요청이에요'})},care:{pickup_name:'가상 버스'},rejection:{reason_text:'[TEST] 버스 미배정'}}});`,
  '@/api/account':`export const RELATION_LABEL={};`,
  '@/api/staff':`export const kstDate=()=>${JSON.stringify(today)}; export const kstDay=x=>x.slice(0,10); export const useCalendar=()=>({}); export const useChecking=()=>[];`,
  '@/v2/parent/data':`export const consultStart=()=>null; export const isOpen=r=>!['completed','rejected'].includes(r.status); export const useTodayRequests=()=>({actNow:[],items:[${JSON.stringify(summary)}],reqs:{}}); export const useChild=()=>({kids:[]}); export const when=x=>x;`,
  '@/v2/parent/ParentV2Layout':`export const Ic={};`,
  '@/v2/parent/BState':`export const BState=()=>null;`,
 });
 const html=render();assert.match(html,/버스 미배정/);assert.match(html,/처리할 수 없는 요청이에요/);assert.doesNotMatch(html,/선생님 확인 완료/);
});

test('[TEST] 고친 준비물에는 이전 챙김 요청의 성공 표시가 붙지 않는다',async()=>{
 const note={id:'n',child_id:'c',note_date:today,sent_at:today+'T00:00:00Z',supplies_checked_at:null,version:2,content:{items:[{key:'supplies',label:'준비물',value:'[TEST] 빨간 목도리',source:{type:'teacher_input'}}]}};
 const {render}=await fixture(`import {renderToStaticMarkup} from 'react-dom/server'; import Note from '@/v2/parent/NoteV2'; export const render=()=>renderToStaticMarkup(<Note/>);`,{
  'react-router':`export const Link=({children})=><a>{children}</a>; export const useParams=()=>({date:${JSON.stringify(today)}});`,
  '@/api/notes':`export const useSuppliesCheck=()=>({data:{supplies_checked_at:'2026-12-30T01:00:00Z'}});`,
  '@/api/meals':`export const useMeals=()=>({});`,
  '@/api/staff':`export const kstDate=()=>${JSON.stringify(today)}; export const kstDay=x=>x.slice(0,10);`,
  '@/v2/parent/data':`export const hm=x=>x; export const md=x=>x; export const useChild=()=>({child:{id:'c',display_name:'가상아이'}}); export const useNotesOn=()=>({data:[${JSON.stringify(note)}]}); export const useMealPhoto=()=>({});`,
  '@/v2/parent/KidPick':`export const KidPick=()=>null;`,
  '@/v2/parent/ParentV2Layout':`export const BackTop=()=>null; export const useBackTo=x=>x;`,
  '@/components/AuthPhoto':`export const AuthPhoto=()=>null;`,
  '@/v2/parent/PhotoZoom':`export default ()=>null;`,
  '@/v2/parent/BState':`export const BState=()=>null;`,
 });
 const html=render();assert.match(html,/빨간 목도리/);assert.doesNotMatch(html,/챙겼어요 ·/);assert.match(html,/<button[^>]*>챙겼어요<\/button>/);
});
