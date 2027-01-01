import assert from 'node:assert/strict';
import test from 'node:test';
import {readFileSync} from 'node:fs';
import {fixture} from './render.mjs';
const stubs={
 '@/components/Toast':`export const useToast=()=>({add:()=>{}});`,
 '@tanstack/react-query':`export const useQuery=()=>({data:[globalThis.pickupCare],dataUpdatedAt:1}),useMutation=()=>({}),useQueryClient=()=>({});`,
 '@/v2/live/OnState':`export const Fail=({children})=><div>{children}</div>,LoadFail=()=>null;`,
 '@/v2/live/ListRow':`export const ListRow=({title,note})=><div>{title}{note}</div>;`,
 '@/v2/live/InboxV2':`export const Empty=()=>null;`,
 '@/v2/live/media':`export const Face=()=>null,useClassId=()=>null,useKidPhotos=()=>()=>null;`,
 '@/v2/live/useSheetDrag':`export const useSheetDrag=()=>({close:()=>{},grab:null});`,
 '@/components/useSheetBack':`export const useSheetBack=()=>{};`,
 '@/api/requests':`export const useRequest=()=>({data:{messages:[],care:globalThis.pickupCare}});`,
};
const {teacher, teacherList}=await fixture(`
 import CareV2, {CareSheet} from '@/v2/live/CareV2';
 import {MemoryRouter} from 'react-router';
 import {renderToStaticMarkup} from 'react-dom/server';
 export const teacherList=()=>renderToStaticMarkup(<MemoryRouter><CareV2/></MemoryRouter>);
 export const teacher=c=>renderToStaticMarkup(<CareSheet c={c} busy={false} onClose={()=>{}} onAct={()=>{}}/>);
`,stubs);
const source=readFileSync('src/features/care/CareSection.tsx','utf8')+`\nexport {Original};\n`;
const {Original,CareSection}=await fixture(source,{
 '@/api/requests':stubs['@/api/requests'],
 '@tanstack/react-query':`export const useQuery=()=>({data:[globalThis.pickupCare],dataUpdatedAt:1}),useMutation=()=>({}),useQueryClient=()=>({});`,
 '@/components/Button':`export const Button=()=>null;`,
 '@/components/Icon':`export const Icon=()=>null;`,
 '@/components/QueryState':`export const QueryState=({children})=><>{children}</>;`,
 '@/components/Toast':`export const useToast=()=>()=>{};`,
 '@/components/Sheet':`export const Sheet=({children})=><div>{children}</div>;`,
 '@/v2/live/CareV2':`export const careWasLine=()=>'';`,
});
const {renderToStaticMarkup}=await import('react-dom/server');
const {createElement}=await import('react');
const base={id:'p',type:'pickup',status:'received',next_action:'confirm',updated_at:'2026-12-30T10:00:00+09:00',created_at:'2026-12-30T10:00:00+09:00',care_date:'2026-12-30',care_checks:['pickup_person'],missing_fields:[],child_name:'하늘',pickup_name:'김아빠',pickup_relation:'father'};
for(const who of ['teacher','director']) {
 const render=c=>{globalThis.pickupCare=c;return who==='teacher'?teacher(c):renderToStaticMarkup(createElement(Original,{id:c.id,type:c.type}));};
 test(`[TEST] ${who}는 원문 사람과 고른 분을 함께 보여 주고 확인할 일을 알려요`,()=>{
  const html=render({...base,pickup_notice:{state:'different',person:'엄마',submitted_relation:null}});
  assert.match(html,/글에는 “엄마”/);assert.match(html,/아빠/);assert.match(html,/누가 오시는지 보호자에게 물어봐 주세요/);
  assert.doesNotMatch(html,/>pickup_person</);
  if(who==='teacher') assert.doesNotMatch(html,/<button[^>]*disabled[^>]*>확인했어요/);
 });
 test(`[TEST] ${who}는 등록값으로 덮기 전에 보낸 관계도 알려요`,()=>{
  const html=render({...base,pickup_notice:{state:'different',person:null,submitted_relation:'mother'}});
  assert.match(html,/보낸 관계는 “엄마”/);assert.match(html,/등록된 관계는 “아빠”/);
 });
 test(`[TEST] ${who}는 아직 못 읽은 것을 같다고 표시하지 않아요`,()=>{
  const html=render({...base,pickup_notice:{state:'pending',person:null,submitted_relation:null}});
  assert.match(html,/같은지 아직 확인하지 못했어요/);assert.match(html,/누가 오시는지 확인해 주세요/);
 });
 test(`[TEST] ${who}는 읽어도 판단할 수 없는 글을 미완료 읽기와 구분해요`,()=>{
  const html=render({...base,pickup_notice:{state:'unclear',person:null,submitted_relation:null}});
  assert.match(html,/글로는 누가 오는지 알기 어려워요/);assert.match(html,/물어봐 주세요/);
  assert.doesNotMatch(html,/같은지 아직 확인하지 못했어요/);
 });
 test(`[TEST] ${who}는 새 사람과 글이 맞으면 옛 경고를 남기지 않아요`,()=>{
  const html=render({...base,care_checks:[],pickup_notice:null});
  assert.doesNotMatch(html,/고른 분은|같은지 아직 확인하지 못했어요|보낸 관계는/);
 });
}

for (const who of ['teacher','director']) test(`[TEST] ${who} 요청 목록에서도 인계자 차이를 바로 볼 수 있어요`,()=>{
 globalThis.pickupCare={...base,care_date:new Date(Date.now()+9*3600_000).toISOString().slice(0,10),pickup_notice:{state:'different',person:'엄마',submitted_relation:null}};
 const html=who==='teacher'?teacherList():renderToStaticMarkup(createElement(CareSection,{all:true}));
 assert.match(html,/글에는 “엄마”/);assert.match(html,/누가 오시는지 보호자에게 물어봐 주세요/);
});

test('[TEST] 버스 하원과 사람 원문이 다르면 고른 하원 방법을 정확히 알려요',()=>{
 const html=teacher({...base,pickup_method:'bus',pickup_name:null,pickup_relation:null,pickup_notice:{state:'different',person:'엄마',submitted_relation:null}});
 assert.match(html,/글에는 “엄마”/);assert.match(html,/고른 하원 방법은 통학버스예요/);
 assert.match(html,/하원 방법과 오는 분/);assert.doesNotMatch(html,/고른 분은 칸에 적힌 분/);
});

test('[TEST] 고른 분 이름과 관계의 끝 글자에 맞춰 말끝을 붙여요',async()=>{
 const {pickupNotice}=await fixture(readFileSync('src/features/care/pickupNotice.ts','utf8'));
 const say=(pickup_name,pickup_relation)=>pickupNotice({pickup_name,pickup_relation,pickup_notice:{state:'different',person:'고모',submitted_relation:null}});
 assert.match(say('하늘이 보호자','other'),/고른 분은 하늘이 보호자 · 그 밖의 보호자예요\./);
 assert.match(say('김하늘','삼촌'),/고른 분은 김하늘 · 삼촌이에요\./);
 assert.match(say(null,null),/고른 분은 칸에 적힌 분이에요\./);
 assert.match(pickupNotice({pickup_relation:'father',pickup_notice:{state:'different',person:null,submitted_relation:'mother'}}),/등록된 관계는 “아빠”예요\./);
});
