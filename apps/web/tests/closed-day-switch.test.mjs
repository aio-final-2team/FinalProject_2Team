import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fixture, shells } from './render.mjs';

const { renderPage, renderHtml } = await fixture(`import {CalendarV2} from '@/v2/live/MoreV2';
  import {renderToStaticMarkup} from 'react-dom/server'; import {MemoryRouter} from 'react-router';
  import {QueryClient,QueryClientProvider} from '@tanstack/react-query';
  export const renderHtml = () => renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><MemoryRouter><CalendarV2/></MemoryRouter></QueryClientProvider>);
  export function renderPage() {let tree;function Capture(){tree=CalendarV2();return null;}
    renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><MemoryRouter initialEntries={['/?date=2026-12-24']}><Capture/></MemoryRouter></QueryClientProvider>);return tree;}`, {
  '@/v2/live/media': `export const AiLine = ({who,children}) => <p><b>{who}</b> · {children}</p>; export const ALLERGY_RE=/.^/,dayLong=d=>d,dayShort=d=>d,Face=()=>null,MealImg=()=>null,thisWeek=()=>({today:'2026-12-23'}),
    useAllergyNames=()=>({}),useClassId=()=>'c',useKids=()=>({}),useMealPhotos=()=>({}),useWeekMenu=()=>({});`,
  '@/components/Toast': 'export const useToast=()=>()=>{};',
  '@/v2/live/OnState': 'export const LoadFail=()=>null,LoadFailLine=LoadFail,Fail=LoadFail,OnState=LoadFail;',
  '@/v2/live/ThreadActions': 'export const Sheet = () => null;', '@/v2/live/DocUploadSheet': 'export default () => null;',
  /* 그림 파일(svg?raw·import.meta.glob)은 시험 묶음이 못 읽어서 그림 부품만 비워요 */
  ...shells,
  '@/components/Brand': 'export const Buddy=()=>null,BuddyMotion=()=>null,SymbolMark=()=>null,Wordmark=()=>null,MainLogo=()=>null;',
  '@/app/session': `export const useSession=()=>({role:globalThis.calendar.role});`,
  '@/api/staff': `export const calendarQuery=()=>({queryKey:['calendar'],queryFn:()=>null,initialData:{items:globalThis.calendar.items??[globalThis.calendar.item],closed_days:[]}}),useConfirmEvent=()=>({isPending:globalThis.calendar.pending,mutate:v=>{globalThis.calendar.sent=v;}});
    export const BUSY_LABEL={},kstDate=()=>'',kstDay=()=>'',kstHm=()=>'',useBusyBlocks=()=>({}),useCreateBusyBlock=()=>({}),
      useDeleteBusyBlock=()=>({}),useNotificationSettings=()=>({}),useSaveNotificationSettings=()=>({});`,
});
const event = { document_id: 'doc', title: '겨울방학', date: '2026-12-24', end_date: '2027-01-03' };
const nodes = node => !node || typeof node !== 'object' ? [] : [node, ...[node.props?.children, node.props?.rows?.map(r => r.node)].flat(Infinity).flatMap(nodes)];
const open = (role, item = {}, pending = false) => {
  globalThis.calendar = { role, pending, item: { ...event, document_title: '안내', location: '', confirmed: true, event_id: 'e1', closed: false, ...item } };
  return nodes(renderPage()).find(n => n.type === 'button' && n.props.children === '쉬는 날로');
};
test.after(() => { delete globalThis.calendar; });

test('[TEST] 원장님은 확인된 일정을 취소하지 않고 바로 쉬는 날로 바꿔요', () => {
  const button = open('director');
  assert.ok(button);
  button.props.onClick();
  assert.deepEqual(globalThis.calendar.sent, { add: { ...event, closed: true } });
  assert.equal(open('director', {}, true).props.disabled, true);
});

test('[TEST] 선생님에게, 그리고 이미 쉬는 날인 일정에는 단추가 없어요', () => {
  assert.equal(open('teacher'), undefined);
  assert.equal(open('director', { closed: true }), undefined);
});


test('[TEST] 담임은 쉬는 날 후보를 보고도 확정·수정하지 못하고 원장님은 확정해요', () => {
  for (const confirmed of [false, true]) {
    open('teacher', { closed: true, confirmed });
    const html = renderHtml();
    assert.match(html, /겨울방학/);
    assert.doesNotMatch(html, /확정하기|쉬는 날로 확정|수정하기|모두 확인|모두 맞아요/);
    if (!confirmed) assert.match(html, /쉬는 날은 원장님이 정해요/);
  }
  open('director', { closed: true, confirmed: false });
  assert.match(renderHtml(), /쉬는 날로 확정/);
});

test('[TEST] 일반 후보는 담임도 확정하고, 후보가 있을 때만 같은 부품으로 에이전트를 알려요', () => {
  open('teacher', { confirmed: false });
  let html = renderHtml();
  assert.match(html, /스케줄 에이전트<\/b> · 가정통신문에서 읽은 일정이에요\. 원문과 맞춰 보고 확정해 주세요\./);
  assert.match(html, /확정하기/);
  assert.doesNotMatch(html, /쉬는 날로 확정/);
  const button = nodes(renderPage()).find(n => n.type === 'button' && n.props.children === '확정하기');
  button.props.onClick();
  assert.deepEqual(globalThis.calendar.sent, { add: { ...event, closed: false } });
  for (const role of ['teacher', 'director']) {
    open(role);
    assert.doesNotMatch(renderHtml(), /가정통신문에서 읽은 일정이에요/);
    globalThis.calendar.items = [globalThis.calendar.item, { ...globalThis.calendar.item, title: '소풍', confirmed: false }];
    assert.equal(renderHtml().split('가정통신문에서 읽은 일정이에요').length, 2);
  }
});
