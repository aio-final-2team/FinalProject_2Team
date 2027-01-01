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
const {teacherList}=await fixture(`
 import CareV2 from '@/v2/live/CareV2';
 import {MemoryRouter} from 'react-router';
 import {renderToStaticMarkup} from 'react-dom/server';
 export const teacherList=()=>renderToStaticMarkup(<MemoryRouter><CareV2/></MemoryRouter>);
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
const today=new Date(Date.now()+9*3600_000).toISOString().slice(0,10);
const base={id:'p',type:'pickup',status:'received',next_action:'confirm',updated_at:`${today}T10:00:00+09:00`,created_at:`${today}T10:00:00+09:00`,care_date:today,care_checks:['pickup_person'],missing_fields:[],child_name:'하늘',pickup_name:'김아빠',pickup_relation:'father'};

test('[TEST] 4번: 아직 대조하지 못한 상태(pending)는 담임·원장 화면에서 빨간색이 아니라 보통 안내색으로 보여요',()=>{
 globalThis.pickupCare={...base,pickup_notice:{state:'pending',person:null,submitted_relation:null}};
 const tHtml=teacherList();
 assert.match(tHtml,/같은지 아직 확인하지 못했어요/);
 assert.doesNotMatch(tHtml,/var\(--danger\)[^>]*>[^<]*같은지 아직 확인하지 못했어요/);
 assert.match(tHtml,/var\(--ink2\)[^>]*>[^<]*같은지 아직 확인하지 못했어요/);

 const dList=renderToStaticMarkup(createElement(CareSection,{all:true}));
 assert.match(dList,/text-ink2[^>]*>[^<]*같은지 아직 확인하지 못했어요/);
 assert.doesNotMatch(dList,/text-danger[^>]*>[^<]*같은지 아직 확인하지 못했어요/);

 const dSheet=renderToStaticMarkup(createElement(Original,{id:'p',type:'pickup'}));
 assert.match(dSheet,/text-ink2[^>]*>[^<]*같은지 아직 확인하지 못했어요/);
 assert.doesNotMatch(dSheet,/text-danger[^>]*>[^<]*같은지 아직 확인하지 못했어요/);
});

test('[TEST] 4번: 실제 차이(different)와 판단 불가(unclear)는 계속 강조색(danger)으로 보여요',()=>{
 for(const notice of [{state:'different',person:'엄마',submitted_relation:null},{state:'unclear',person:null,submitted_relation:null}]) {
  globalThis.pickupCare={...base,pickup_notice:notice};
  assert.match(teacherList(),/var\(--danger\)/);
  assert.match(renderToStaticMarkup(createElement(CareSection,{all:true})),/text-danger/);
  assert.match(renderToStaticMarkup(createElement(Original,{id:'p',type:'pickup'})),/text-danger/);
 }
});
