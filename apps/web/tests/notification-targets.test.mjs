import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const nodes = x => x == null ? [] : Array.isArray(x) ? x.flatMap(nodes) : typeof x === 'object' ? [x, ...nodes(x.props?.children)] : [];
const hooks = `export * from 'react'; export const useState = v => [typeof v === 'function' ? v() : v, () => {}];
  export const useMemo = f => f(); export const useEffect = () => {};`;
const common = {
  '@/components/Icon': 'export const Icon = () => null;',
  '@/components/Brand': 'export const SymbolMark = () => null; export const Buddy = SymbolMark;',
  '@/components/QueryState': 'export const QueryState = () => null; export const StaleBanner = QueryState;',
  '@/components/ScreenTop': 'export const ScreenTop = () => null;',
  '@/components/Markdown': 'export const Markdown = () => null;',
  react: hooks,
  'react-router': `export const Link = 'a'; export const useNavigate = () => to => globalThis.alertCheck.to = to;
    export const useParams = () => ({}); export const useSearchParams = () => [new URLSearchParams(), () => {}];`,
  '@tanstack/react-query': `export const useQueryClient = () => ({}); export const useQuery = () => ({}); export const useMutation = () => ({});`,
  '@/api/notifications': `export const distinctNotifications = x => x; export const useNotifications = () => ({data:{items:[globalThis.alertCheck.n]}});
    export const useReadNotification = () => ({mutate: id => globalThis.alertCheck.read.push(id)});`,
  '@/api/cards': `export const useAllCards = () => globalThis.alertCheck.cards;`,
  '@/app/usePushOpen': `export const usePushOpen = (list, open) => { globalThis.alertCheck.pushOpen = open; };`,
  '@/app/session': 'export const HOME = {}; export const useSession = () => ({});',
  '@/app/theme': 'export const useTheme = () => ({}); export const setTheme = () => {};',
  '@/api/staff': `export const kstDate = () => '2026-12-30'; export const kstDay = x => x.slice(0,10); export const useCalendar = () => ({}); export const calendarQuery = () => ({});`,
  '@/v2/MonthCal': 'export const EventRow = () => null; export const MonthCal = EventRow; export const ScheduleList = EventRow; export const useSchedule = () => ({});',
  '@/v2/parent/ParentV2Layout': 'export const Ic = {}; export const Av = () => null; export const BackTop = () => null;',
  '@/v2/parent/data': `export const md = x => x; export const hm = x => x; export const findNote = () => Promise.resolve(null);
    export const useTodayBooking = () => null; export const useTodayRequests = () => ({});
    export const useChild = () => ({kids: [{id:'noel',classroom_id:'star'},{id:'bada',classroom_id:'sun'}], pick: id => globalThis.alertCheck.picked = id});`,
};
const { TeacherNotifications, AlertsV2 } = await fixture(`
  export { TeacherNotifications } from '@/features/common/NotificationList';
  export { AlertsV2 } from '@/v2/parent/MoreV2';
`, common);
function setup(n, cards = []) {
  globalThis.alertCheck = {n:{id:11555,kind:'new_card',title:'[TEST] 알림',body:null,request_id:null,subject_type:null,subject_id:null,read_at:null,deliver_after:'2026-12-30T04:00:00Z',...n},cards,read:[]};
  return globalThis.alertCheck;
}
function staffClick(n, cards = []) {
  const state = setup(n,cards);
  const tree = TeacherNotifications({role:'teacher'});
  nodes(tree).find(x => x.props?.onClick).props.onClick();
  return state;
}
test('[TEST] 하원 알림은 해당 요청을 바로 연다', () => {
  const state = staffClick({kind:'care_requested',request_id:'pickup-1',target:{kind:'care',id:'pickup-1'}});
  assert.equal(state.to, '/teacher/care?request=pickup-1');
});
test('[TEST] 지각·결석 알림은 카드 목록에 없는 원문도 바로 연다', () => {
  const state = staffClick({kind:'new_card',request_id:'late-1',target:{kind:'request',id:'late-1'}});
  assert.ok(state.to.includes('late-1'), `원문 번호 없는 목적지: ${state.to}`);
});
test('[TEST] 20일 전 정정은 서버의 원래 날짜와 아이로 연다', () => {
  const state = setup({kind:'note_corrected',subject_id:'note-10',target:{kind:'daily_note',id:'note-10',child_id:'noel',note_date:'2026-12-10'}});
  AlertsV2(); state.pushOpen(state.n);
  assert.equal(state.to,'/parent/notes/2026-12-10'); assert.equal(state.picked,'noel');
});
for (const kind of ['class_meetup_fixed','class_meetup_cancelled']) test(`[TEST] ${kind}는 다른 아이 반의 해당 모임을 연다`, () => {
  const state = setup({kind,subject_type:'class_meetup',subject_id:'meetup-noel',target:{kind:'class_meetup',id:'meetup-noel',classroom_id:'star',child_id:'noel'}});
  AlertsV2(); state.pushOpen(state.n);
  assert.ok(state.to.includes('meetup-noel'), `모임 번호 없는 목적지: ${state.to}`);
  assert.equal(state.picked, 'noel');
});
test('[TEST] 기존 카드 원문과 읽음 처리는 작동한다', () => {
  const state = staffClick({request_id:'r1'},[{requestId:'r1',id:'c1',title:'[TEST] 결석',type:'inquiry'}]);
  assert.equal(state.to,'/teacher/inbox/c1'); assert.deepEqual(state.read,[11555]);
});

for (const [kind, target, to] of [
  ['join_requested',{kind:'join_requests'},'/teacher/join-requests'],
  ['new_card',{kind:'consultation',id:'consult-old'},'/teacher/consults/consult-old'],
  ['org_post',{kind:'org_post',id:'notice-old'},'/teacher/feed?tab=org&post=notice-old'],
]) test(`[TEST] ${kind}의 서버 대상은 목록과 폰 알림에서 같다`, () => {
  const state = staffClick({kind,target}); assert.equal(state.to,to);
  state.pushOpen(state.n); assert.equal(state.to,to);
});
test('[TEST] 볼 수 없는 대상은 받은함으로 보내지 않는다', () => {
  const state = staffClick({target:{kind:'unavailable'}}); assert.equal(state.to,undefined);
});
test('[TEST] 지난·취소 모임은 접힌 목록 밖에 원문이 보인다', async () => {
  const {render} = await fixture(`import {renderToStaticMarkup} from 'react-dom/server'; import {MeetupsV2} from '@/v2/parent/MeetupsV2'; export const render = () => renderToStaticMarkup(<MeetupsV2 classroomId="star" targetId="m-old" />);`, {
    ...common,
    '@tanstack/react-query': `export const useQueryClient=()=>({}); export const useMutation=()=>({}); export const useQuery=()=>({data:{items:[{id:'m-old',title:'[TEST] 취소된 겨울 모임',status:'cancelled',place:'공원',slots:[],fixed_slot_id:null,attendees:[],attendance_count:0}]}});`,
    '@/components/Toast': 'export const useToast=()=>()=>{};',
  });
  const html = render(); assert.match(html,/알림의 모임/); assert.match(html,/취소된 겨울 모임/); assert.match(html,/취소됨/);
});

test('[TEST] 보호자 원 소식은 원래 글 하나를 연다', () => {
  const state = setup({kind:'org_post',target:{kind:'org_post',id:'org-old'}});
  AlertsV2(); state.pushOpen(state.n);
  assert.equal(state.to,'/parent/feed?tab=org&post=org-old');
});
test('[TEST] 폰 알림이 첫 50건 밖이면 해당 알림을 직접 읽어 같은 대상을 연다', async () => {
  const expected={id:123,target:{kind:'daily_note',id:'old',note_date:'2026-01-01',child_id:'noel'}};
  globalThis.pushTest={expected};
  const {usePushOpen}=await fixture(`export {usePushOpen} from '@/app/usePushOpen';`, {
    react:`export const useEffect=f=>{globalThis.pushTest.effect=f;};`,
    'react-router':`export const useSearchParams=()=>[new URLSearchParams('push=123'),()=>{}];`,
    '@/api/client':`export const api=async(path)=>{globalThis.pushTest.path=path;return {notification:globalThis.pushTest.expected};};`,
  });
  usePushOpen({refetch:async()=>({data:{items:[]}})}, n=>globalThis.pushTest.opened=n);
  const cleanup=globalThis.pushTest.effect();
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(globalThis.pushTest.opened,expected);
  assert.equal(globalThis.pushTest.path,'/api/v1/notifications/123/read'); cleanup();
});
