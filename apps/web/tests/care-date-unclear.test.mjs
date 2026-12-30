import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';
const { render, careWhen }=await fixture(`
import { CareSheet, careWhen } from '@/v2/live/CareV2';
import { renderToStaticMarkup } from 'react-dom/server';
export { careWhen };
export const render=(c)=>renderToStaticMarkup(<CareSheet c={c} busy={false} onClose={()=>{}} onAct={()=>{}}/>);
`,{
 '@/components/Toast':`export const useToast=()=>({add:()=>{}});`,
 '@/v2/live/OnState':`export const Fail=({children})=><div>{children}</div>,LoadFail=()=>null;`,
 '@/v2/live/ListRow':`export const ListRow=()=>null;`,
 '@/v2/live/InboxV2':`export const Empty=()=>null;`,
 '@/v2/live/media':`export const Face=()=>null,useClassId=()=>null,useKidPhotos=()=>()=>null;`,
 '@/v2/live/useSheetDrag':`export const useSheetDrag=()=>({close:()=>{},grab:null});`,
 '@/components/useSheetBack':`export const useSheetBack=()=>{};`,
 '@/api/requests':`export const useRequest=()=>({data:{messages:[]}});`,
});
const base={id:'p',type:'pickup',status:'received',next_action:'confirm',updated_at:'2027-01-04T10:00:00+09:00',created_at:'2027-01-04T10:00:00+09:00',care_date:'2027-01-04',date_unclear:true,care_checks:['date'],pickup_time:'16:00',missing_fields:[],child_name:'하늘'};
for(const status of ['received','assigned']) test(`[TEST] ${status}에서 날짜를 모르면 시간 대신 확인 안내와 잠긴 단추를 보여요`,()=>{
 const html=render({...base,status,next_action:status==='received'?'confirm':'complete'});
 assert.equal(careWhen(base),'날짜 확인');
 assert.match(html,/언제 할 일인지 아직 몰라요/);
 assert.match(html,/<button[^>]+disabled=""[^>]*>(확인했어요|인계했어요)<\/button>/);
 assert.doesNotMatch(html,/보낸 날에 뒀어요/);
});
test('[TEST] 날짜가 정해지면 원래 시간과 확인 단추가 돌아와요',()=>{
 const c={...base,date_unclear:false,care_checks:[],care_date:'2027-01-08'};
 assert.equal(careWhen(c),'16:00');
 assert.doesNotMatch(render(c),/<button[^>]+disabled=""[^>]*>확인했어요/);
});
