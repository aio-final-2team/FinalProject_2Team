import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const baseMocks = {
  'react-router': `
    export const Link = ({ to, className, children }) => <a href={to} className={className}>{children}</a>;
    export const useParams = () => ({ childId: 'c1' });
    export const useLocation = () => ({ state: null, search: '' });
    export const useSearchParams = () => [new URLSearchParams('date=2026-12-30'), () => {}];
    export const useNavigate = () => () => {};
  `,
  '@tanstack/react-query': `
    export const useQuery = () => ({ data: [], isError: false, isLoading: false, isSuccess: true, refetch: async () => {} });
    export const useQueries = () => [];
    export const useMutation = () => ({ isPending: false, isSuccess: false, isError: false, mutate: () => {} });
  `,
  '@/api/cards': `export const readInbox = async () => ({items:[],total:0});`,
  '@/api/client': `export class ApiError extends Error { constructor(status, message) { super(message); this.status = status; } } export const api = async () => ({});`,
  '@/api/care': `export const careDay = () => '2026-12-30'; export const careToCheck = () => false; export const useCareRequests = () => ({ data: [], isError: false, isPending: false, refetch: async () => {} });`,
  '@/api/feed': `export const usePhotoUrl = () => ({ data: undefined });`,
  '@/api/notes': `export const useNotes = () => ({ data: globalThis.__notes, isError: false, isLoading: false, refetch: async () => {} });`,
  '@/api/requests': `export const useRequest = (id) => {
    const data = globalThis.__reqs?.[id];
    return { data, isError: false, isPending: !data, isFetching: !data, isSuccess: !!data,
      refetch: async () => {}, ...globalThis.__replyQuery };
  };`,
  '@/api/reviews': `export const findCardsOf = async () => new Map(); export const useCardsOf = () => ({ data: new Map([['r-wait', { id: 'card-1' }]]) });`,
  '@/api/staff': `export const calendarQuery = () => ({ queryKey: ['cal'], queryFn: async () => ({}) });`,
  '@/app/session': `export const useSession = () => ({ user: { classrooms: [{ name: '하늘반' }] } });`,
  '@/v2/live/careClock': `export const careOrder = () => 0;`,
  '@/v2/live/Icons': `export const Back = () => null; export const Chev = () => null;`,
  '@/v2/live/media': `
    export const Face = ({ name }) => <span>{name}</span>;
    export const NoClass = () => null;
    export const dayLong = (d) => d;
    export const thisWeek = () => ({ today: '2026-12-30', from: '2026-12-28', to: '2027-01-03' });
    export const useClassId = () => 'cls-1';
    export const useKids = () => ({ data: [{ id: 'c1', display_name: '민수' }], isError: false, isSuccess: true, refetch: async () => {} });
    export const useMealPhotos = () => ({ data: [] });
    export const useTodayNotes = () => ({ data: globalThis.__notes, isError: false, refetch: async () => {} });
  `,
  '@/v2/live/NotesFlowV2': `export const useTodayNotes = () => ({ data: globalThis.__notes, isError: false, refetch: async () => {} });`,
  '@/v2/live/NoteCorrectSheet': `export const NoteCorrectSheet = () => null;`,
  '@/v2/live/OnState': `
    export const OnState = ({ title }) => <div>{title}</div>;
    export const LoadFail = ({ title }) => <div>{title}</div>;
    export const LoadFailLine = ({ text }) => <div>{text}</div>;
    export const Fail = ({ children }) => <div>{children}</div>;
    export const Who = ({ side }) => <span>{side}</span>;
  `,
  '@/v2/live/pastDays': `export const PAGE = 10; export const SPAN = 60; export const daysBefore = () => []; export const spanOf = () => 1;`,
  '@/v2/live/RecordSheet': `export default function RecordSheet() { return null; }`,
  '@/v2/live/when': `export const dayWord = () => '오늘'; export const hm = () => '10:00'; export const mdText = () => '12월 30일';`,
};

const { drawKids, drawSentOne, isNoteReplyDone } = await fixture(`
  import { renderToStaticMarkup } from 'react-dom/server';
  import { HomeKids } from '@/v2/live/HomeParts';
  import { SentOne } from '@/v2/live/SentNotesV2';
  export { isNoteReplyDone } from '@/domain/status';
  export const drawKids = (notes) => {
    globalThis.__notes = notes;
    return renderToStaticMarkup(<HomeKids />);
  };
  export const drawSentOne = (notes, reqs) => {
    globalThis.__notes = notes;
    globalThis.__reqs = reqs;
    return renderToStaticMarkup(<SentOne />);
  };
`, baseMocks);

test('[TEST] isNoteReplyDone: 끝난 답장 상태 판정', () => {
  for (const st of ['sent_or_booked', 'completed', 'rejected']) assert.equal(isNoteReplyDone(st), true, st);
  for (const st of ['received', 'classified', 'needs_info', 'assigned', 'awaiting_review', 'escalated', 'on_hold', 'approved', '', undefined, null])
    assert.equal(isNoteReplyDone(st), false, String(st));
});

const makeNote = (replies) => ({
  id: 'n1',
  child_id: 'c1',
  note_date: '2026-12-30',
  status: 'sent',
  sent_at: '2026-12-30T01:00:00Z',
  open_checks: [],
  content: { items: [] },
  replies,
});

const makeReply = (request_id, status, body = '[TEST] 답장') => ({
  request_id,
  status,
  body,
  created_at: '2026-12-30T02:00:00Z',
});

test('[TEST] HomeKids: 거절·취소된 답장(rejected)만 있으면 답장 배지가 남지 않는다', () => {
  const html = drawKids([makeNote([makeReply('r-rej', 'rejected')])]);
  assert.doesNotMatch(html, /class="st">답장</);
});

test('[TEST] HomeKids: 끝난 답장(sent_or_booked, completed)만 있으면 답장 배지가 남지 않는다', () => {
  const html = drawKids([makeNote([makeReply('r1', 'sent_or_booked'), makeReply('r2', 'completed')])]);
  assert.doesNotMatch(html, /class="st">답장</);
});

test('[TEST] HomeKids: rejected와 awaiting_review가 함께 있으면 답장 배지가 보인다', () => {
  const html = drawKids([makeNote([makeReply('r-rej', 'rejected'), makeReply('r-wait', 'awaiting_review')])]);
  assert.match(html, /class="st">답장</);
});

test('[TEST] SentOne: 거절된 답장은 거절한 글이에요만 보이고 답하기/처리 마침 문구는 없다', () => {
  const html = drawSentOne(
    [makeNote([makeReply('r-rej', 'rejected')])],
    { 'r-rej': { request: { status: 'rejected', resolution: 'rejected' }, messages: [] } },
  );
  assert.match(html, /거절한 글이에요/);
  assert.doesNotMatch(html, /취소된 글이에요/);
  assert.doesNotMatch(html, /처리를 마쳤어요/);
  assert.doesNotMatch(html, /아직 답하지 않았어요/);
  assert.doesNotMatch(html, /받은함에서 답하기/);
});

test('[TEST] SentOne: 취소된 답장(status=rejected, resolution=cancelled)은 취소된 글이에요로 보인다', () => {
  const html = drawSentOne(
    [makeNote([makeReply('r-can', 'rejected')])],
    { 'r-can': { request: { status: 'rejected', resolution: 'cancelled' }, messages: [] } },
  );
  assert.match(html, /취소된 글이에요/);
  assert.doesNotMatch(html, /거절한 글이에요/);
  assert.doesNotMatch(html, /처리를 마쳤어요/);
  assert.doesNotMatch(html, /아직 답하지 않았어요/);
  assert.doesNotMatch(html, /받은함에서 답하기/);
});

test('[TEST] SentOne: completed·sent_or_booked 답장은 답장 본문이 아직 없으면 처리를 마쳤어요가 보인다', () => {
  for (const st of ['completed', 'sent_or_booked']) {
    const html = drawSentOne(
      [makeNote([makeReply('r-done', st)])],
      { 'r-done': { request: { status: st }, messages: [] } },
    );
    assert.match(html, /처리를 마쳤어요/);
    assert.doesNotMatch(html, /아직 답하지 않았어요/);
    assert.doesNotMatch(html, /거절한 글이에요/);
  }
});

test('[TEST] SentOne: 아직 안 끝난 답장(received)은 아직 답하지 않았어요와 받은함에서 답하기가 보인다', () => {
  const html = drawSentOne(
    [makeNote([makeReply('r-open', 'received')])],
    { 'r-open': { request: { status: 'received' }, messages: [] } },
  );
  assert.match(html, /아직 답하지 않았어요/);
  assert.match(html, /받은함에서 답하기/);
});

function drawRejected(query, detail) {
  globalThis.__replyQuery = query;
  try {
    return drawSentOne([makeNote([makeReply('r-state', 'rejected', '[TEST] 보호자 원문')])], { 'r-state': detail });
  } finally { delete globalThis.__replyQuery; }
}
const cancelled = { request: { status: 'rejected', resolution: 'cancelled', is_closed: true }, messages: [] };
const teacherRejected = { request: { status: 'rejected', resolution: 'rejected', is_closed: true }, messages: [] };
const notYet = { request: { status: 'awaiting_review', resolution: null, is_closed: false }, messages: [] };
for (const [name, query, detail] of [
  ['상세 pending', { isPending: true, isFetching: true, isSuccess: false }, undefined],
  ['상세 실패', { isError: true, isPending: false, isFetching: false, isSuccess: false }, undefined],
  ['거절되기 전 상세를 다시 읽는 중', { isFetching: true }, notYet],
  ['거절되기 전 상세를 다시 읽다 실패', { isError: true, isSuccess: false, isFetching: false }, notYet],
]) {
  test(`[TEST] SentOne: ${name}에는 취소·거절을 단정하지 않고 원문을 유지해요`, () => {
    const html = drawRejected(query, detail);
    assert.match(html, /\[TEST\] 보호자 원문/);
    assert.doesNotMatch(html, /거절한 글이에요|취소된 글이에요/);
    if (query.isError) assert.match(html, /보낸 답장을 불러오지 못했어요/);
  });
}
for (const [name, query] of [['다시 읽는 중', { isFetching: true }], ['다시 읽다 실패', { isError: true, isSuccess: false }]]) {
  test(`[TEST] SentOne: 끝난 글로 읽은 뒤에는 ${name}에도 취소·거절 문구가 사라지지 않아요`, () => {
    assert.match(drawRejected(query, cancelled), /취소된 글이에요/);
    assert.match(drawRejected(query, teacherRejected), /거절한 글이에요/);
  });
}
test('[TEST] SentOne: 상세 실패 → 재시도 pending → 취소 상세 성공 → 선생님 거절 상세 성공', () => {
  assert.match(drawRejected({ isError:true, isSuccess:false, isPending:false, isFetching:false }), /보낸 답장을 불러오지 못했어요/);
  assert.doesNotMatch(drawRejected({ isPending:true, isFetching:true, isSuccess:false }), /거절한 글이에요|취소된 글이에요/);
  const success = drawRejected({}, cancelled);
  assert.match(success, /취소된 글이에요/);
  assert.doesNotMatch(success, /거절한 글이에요|보낸 답장을 불러오지 못했어요/);
  assert.match(drawRejected({}, teacherRejected), /거절한 글이에요/);
});
