import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fixture } from './render.mjs';

const { page } = await fixture(`import {NoticesV2,CalendarV2} from '@/v2/live/MoreV2'; import DocumentV2 from '@/v2/live/DocumentV2';
  import {renderToStaticMarkup} from 'react-dom/server'; import {MemoryRouter} from 'react-router';
  import {QueryClient,QueryClientProvider} from '@tanstack/react-query';
  const screens={NoticesV2,DocumentV2,CalendarV2};
  export const page=(name,entry='/')=>{const Screen=screens[name];return renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><MemoryRouter initialEntries={[entry]}><Screen/></MemoryRouter></QueryClientProvider>);}`, {
  '@/app/session': `export const useSession=()=>({role:globalThis.docs.role,user:{classroom_ids:[]}});`,
  '@/components/Toast': 'export const useToast=()=>()=>{};',
  '@/api/documents': `export const DOC_TYPE_LABEL={notice:'가정통신문',menu:'식단표'},useDocuments=()=>({isSuccess:true,data:globalThis.docs.list??[globalThis.docs.doc]}),useDocument=()=>({data:globalThis.docs.doc}),useRenameDocument=()=>({}),useWithdrawDocument=()=>({});`,
  '@/api/staff': `const date='2026-12-24',s=(document_id,document_title)=>({document_id,document_title,location:''});
    export const calendarQuery=()=>({queryKey:['calendar'],queryFn:()=>null,initialData:{items:globalThis.docs.items??[{...s('d1','겨울방학 안내'),date,end_date:null,title:'방학',conflict:true,conflict_dates:[date]}]}}),useConfirmEvent=()=>({});
    export const BUSY_LABEL={},kstDate=()=>'',kstDay=()=>'',kstHm=()=>'',useBusyBlocks=()=>({}),useCreateBusyBlock=()=>({}),useDeleteBusyBlock=()=>({}),useNotificationSettings=()=>({}),useSaveNotificationSettings=()=>({});`,
  '@/v2/live/media': `export const AiLine = () => null; export const ALLERGY_RE=/.^/,dayLong=d=>d,dayShort=d=>d,Face=()=>null,MealImg=()=>null,thisWeek=()=>({today:'2026-12-24',from:'2026-12-21'}),
    useAllergyNames=()=>({}),useClassId=()=>'c',useKids=()=>({}),useMealPhotos=()=>({}),useWeekMenu=()=>({});`,
  '@/v2/live/OnState': 'export const LoadFail=()=>null,LoadFailLine=LoadFail,Fail=LoadFail,OnState=LoadFail;',
  '@/v2/live/InboxV2': 'export const Empty=()=>null;', '@/v2/live/AudienceCard': 'export default ()=>null;', '@/v2/live/ThreadActions': 'export const Sheet = () => null;', '@/v2/live/DocUploadSheet': 'export default ()=>null;',
});
const doc = { id: 'd1', title: '겨울방학 안내', doc_type: 'notice', status: 'active', effective_from: '2026-12-21', effective_to: null, chunks: [{ index: 0, location: '본문', content: '방학이에요' }] };
const open = (role, ...at) => { globalThis.docs = { role, doc }; return page(...at); };
test.after(() => { delete globalThis.docs; });

test('[TEST] 원장님은 현황에서 올린 자료 목록과 원문을 원장 주소로 열어요', () => {
  const director = readFileSync('src/app/router.tsx', 'utf8').split('path: "/director"')[1].split('path: "/parent"')[0];
  assert.match(director, /path: "notices"[^\n]*NoticesV2/);
  assert.match(director, /path: "class\/:id"[^\n]*DocumentV2/);
  assert.match(readFileSync('src/features/director/OverviewPage.tsx', 'utf8'), /to="\/director\/notices"/);
  for (const [html, links] of [[open('director', 'NoticesV2'), ['/director/overview', '/director/class/d1?from=notices']],
    [open('director', 'DocumentV2'), ['/director/notices']], [open('director', 'CalendarV2'), ['/director/class/d1']]]) {
    for (const link of links) assert.ok(html.includes(`href="${link}"`), link);
    assert.doesNotMatch(html, /\/teacher\//);
  }
});

test('[TEST] 선생님 화면의 이름과 주소는 그대로예요', () => {
  assert.match(open('teacher', 'NoticesV2'), /href="\/teacher\/all".*<h1>가정통신문<\/h1>.*href="\/teacher\/class\/d1\?from=notices"/);
  assert.match(open('teacher', 'DocumentV2', '/?from=notices'), /href="\/teacher\/notices".*가정통신문/);
  assert.match(open('teacher', 'DocumentV2'), /href="\/teacher\/calendar".*원 일정/);
  assert.match(open('teacher', 'CalendarV2'), /href="\/teacher\/class\/d1"/);
});

test('[TEST] 다르게 적힌 자료는 맨 위에 한 번만, 식단표 파일은 선생님 목록에 두 번 나오지 않아요', () => {
  const list = [{ ...doc, id: 'ask', open_conflicts: 1 }, { ...doc, id: 'menu', doc_type: 'menu' }, doc];
  const draw = (role) => { globalThis.docs = { role, doc, list }; return page('NoticesV2'); };
  const count = (html, id) => html.split(`/class/${id}?from=notices`).length - 1;
  assert.deepEqual(['ask', 'menu', 'd1'].map((id) => count(draw('teacher'), id)), [1, 0, 1]);
  assert.deepEqual(['ask', 'menu', 'd1'].map((id) => count(draw('director'), id)), [1, 1, 1]);
});


test('[TEST] 서버가 같은 엇갈림으로 준 행사는 이름이 달라도 두 원문을 같이 보여요', () => {
  const base = { date: '2026-12-24', end_date: null, conflict: true, conflict_dates: ['2026-12-24', '2026-12-25'], conflict_group_id: 'check1', confirmed: false, location: '' };
  globalThis.docs = { role: 'director', doc, items: [{ ...base, document_id: 'a', title: '겨울방학', document_title: '12월 안내' }, { ...base, date: '2026-12-25', document_id: 'b', title: '겨울 쉼', document_title: '방학 통신문' }] };
  const html = page('CalendarV2');
  assert.equal(html.split('날짜 비교').length, 2);
  assert.match(html, /href="\/director\/class\/a".*12월 안내.*href="\/director\/class\/b".*방학 통신문/);
});

test('[TEST] 자료 내리기는 서버가 내려도 된다고 한 자료에만 보여요', () => {
  const draw = (withdraw) => { globalThis.docs = { role: 'teacher', doc: { ...doc, withdraw } }; return page('DocumentV2'); };
  const counts = { events: 1, closed_days: 0, menu_days: 0 };
  assert.match(draw({ allowed: true, ...counts }), /자료 내리기/);
  for (const no of [{ allowed: false, ...counts }, null, undefined]) assert.doesNotMatch(draw(no), /자료 내리기/);
});
