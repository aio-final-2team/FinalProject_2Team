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
  '@/api/documents': `export const DOC_TYPE_LABEL={notice:'가정통신문'},useDocuments=()=>({isSuccess:true,data:[globalThis.docs.doc]}),useDocument=()=>({data:globalThis.docs.doc}),useRenameDocument=()=>({});`,
  '@/api/staff': `const date='2026-12-24',s=(document_id,document_title)=>({document_id,document_title,location:''});
    export const calendarQuery=()=>({queryKey:['calendar'],queryFn:()=>null,initialData:{items:[{...s('d1','겨울방학 안내'),date,end_date:null,title:'방학',conflict:true,conflict_dates:[date]}]}}),useConfirmEvent=()=>({});
    export const BUSY_LABEL={},kstDate=()=>'',kstDay=()=>'',kstHm=()=>'',useBusyBlocks=()=>({}),useCreateBusyBlock=()=>({}),useDeleteBusyBlock=()=>({}),useNotificationSettings=()=>({}),useSaveNotificationSettings=()=>({});`,
  '@/v2/live/media': `export const AiLine = () => null; export const ALLERGY_RE=/.^/,dayLong=d=>d,dayShort=d=>d,Face=()=>null,MealImg=()=>null,thisWeek=()=>({today:'2026-12-24',from:'2026-12-21'}),
    useAllergyNames=()=>({}),useClassId=()=>'c',useKids=()=>({}),useMealPhotos=()=>({}),useWeekMenu=()=>({});`,
  '@/v2/live/OnState': 'export const LoadFail=()=>null,LoadFailLine=LoadFail,Fail=LoadFail,OnState=LoadFail;',
  '@/v2/live/InboxV2': 'export const Empty=()=>null;', '@/v2/live/AudienceCard': 'export default ()=>null;', '@/v2/live/DocUploadSheet': 'export default ()=>null;',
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
