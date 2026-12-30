import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { consultHtml, reviewHtml, docSummary } = await fixture(`
  import { createElement } from 'react';
  import { renderToStaticMarkup } from 'react-dom/server';
  import { MemoryRouter } from 'react-router';
  import { ConsultLine } from '@/v2/parent/Todo';
  import ReviewSheet from '@/v2/live/ReviewsV2';
  import { docKind, docTitle } from '@/domain/docTitle';

  export const consultHtml = (props) =>
    renderToStaticMarkup(createElement(MemoryRouter, null, createElement(ConsultLine, props)));

  export const reviewHtml = (ids) =>
    renderToStaticMarkup(createElement(MemoryRouter, null, createElement(ReviewSheet, { ids, onClose() {} })));

  export const docSummary = (d) => ({ title: docTitle(d), kind: docKind(d) });
`, {
  'react-router': `export const Link = ({ to, className, children, ...rest }) => { const R = globalThis.React; return R.createElement('a', { href: to, className, ...rest }, children); }; export const MemoryRouter = ({ children }) => children; export const Navigate = () => null; export const useLocation = () => ({ pathname: '/' }); export const useParams = () => ({}); export const useSearchParams = () => [new URLSearchParams(), () => {}];`,
  '@tanstack/react-query': `export const useQueryClient = () => ({ invalidateQueries() {} });`,
  '@/api/client': `export class ApiError extends Error {}`,
  '@/api/requests': `export const TYPE_LABEL = { inquiry: '문의', consultation: '상담', complaint: '민원', medication: '투약', pickup: '하원' }; export const useRequest = () => ({}); export const reqTitle = (t) => t;`,
  '@/api/account': `export const RELATION_LABEL = {};`,
  '@/api/staff': `export const kstDate = () => '2026-12-30'; export const kstDay = (s) => s.slice(0, 10); export const useCalendar = () => ({}); export const useChecking = () => ({});`,
  '@/api/documents': `export const DOC_TYPE_LABEL = { menu: '식단표', notice: '가정통신문' };`,
  '@/api/reviews': `export const useCardsOf = () => ({}); export const useReviewList = () => ({}); export const useStaffReviews = () => ({ list: { data: globalThis.reviews ?? [], isError: false, isPending: false, isFetching: false }, decide: { isPending: false, isSuccess: false, variables: {}, mutate() {} } });`,
  '@/features/reviews/ReviewsPage': `export const eventConflictLines = () => []; export const holdMessages = () => []; export const original = () => null; export const reasonText = (r) => r.reason || '확인 필요';`,
  '@/features/notes/MissingFields': `export const MissingHint = () => null;`,
  '@/components/useSheetBack': `export const useSheetBack = () => {};`,
  '@/v2/parent/ParentV2Layout': `export const Ic = { tConsult: null, tInquiry: null, tComplaint: null, tMed: null, tPickup: null, chev: null };`,
  '@/v2/parent/data': `export const consultStart = (r) => r.consult_start ?? null; export const isOpen = () => false; export const useChild = () => ({ kids: [{ id: 'c1' }] }); export const useTodayRequests = () => ({}); export const when = (iso) => iso.slice(5, 16).replace('T', ' ');`,
  '@/v2/parent/BState': `export const BState = ({ children }) => children;`,
  '@/v2/parent/RequestReading': `export const isReading = () => false; export const RequestReading = () => null;`,
  '@/v2/live/Icons': `export const Chev = () => null;`,
  '@/v2/live/OnState': `export const LoadFail = () => null;`,
  '@/v2/live/Preparation': `export const Preparation = () => null;`,
  '@/v2/live/useSheetDrag': `export const useSheetDrag = () => ({ grab: null, close() {} });`,
});

const { requestsHtml } = await fixture(`
  import { createElement } from 'react';
  import { renderToStaticMarkup } from 'react-dom/server';
  import { MemoryRouter } from 'react-router';
  import { RequestsV2 } from '@/v2/parent/RequestsV2';

  export const requestsHtml = () =>
    renderToStaticMarkup(createElement(MemoryRouter, null, createElement(RequestsV2)));
`, {
  'react-router': `export const Link = ({ to, className, children, ...rest }) => { const R = globalThis.React; return R.createElement('a', { href: to, className, ...rest }, children); }; export const MemoryRouter = ({ children }) => children; export const useParams = () => ({}); export const useSearchParams = () => [new URLSearchParams(), () => {}];`,
  '@/api/requests': `export const TYPE_LABEL = { inquiry: '문의', consultation: '상담', complaint: '민원', medication: '투약', pickup: '하원' }; export const useRequest = () => ({}); export const reqTitle = (t) => t;`,
  '@/api/notifications': `export const useNotifications = () => ({ isPending: false, data: { items: [] } }); export const useReadNotification = () => ({ mutate() {} });`,
  '@/api/account': `export const RELATION_LABEL = {};`,
  '@/api/staff': `export const kstDate = () => '2026-12-30'; export const kstDay = (s) => s.slice(0, 10); export const useCalendar = () => ({}); export const useChecking = () => ({});`,
  '@/features/parent/RequestDetailPage': `export const RequestThread = () => null;`,
  '@/v2/parent/ParentV2Layout': `export const Ic = { tConsult: null, tInquiry: null, tComplaint: null, tMed: null, tPickup: null, chev: null, video: null }; export const Top = () => null; export const useBackTo = () => ({ to: '', label: '' });`,
  '@/v2/parent/data': `export const consultStart = (r) => r.consult_start ?? null; export const isOpen = () => false; export const useChild = () => ({ kids: [{ id: 'c1' }] }); export const useTodayRequests = () => ({ reqs: { isPending: false, isError: false, refetch() {} }, items: globalThis.requestRows ?? [] }); export const useBookedConsults = () => ({ coming: [], loading: false, start: (id) => (globalThis.requestRows ?? []).find((r) => r.id === id)?.consult_start ?? null, isOver: () => false }); export const when = (iso) => iso.slice(5, 16).replace('T', ' ');`,
  '@/v2/parent/BState': `export const BState = ({ children }) => children;`,
  '@/v2/parent/RequestReading': `export const isReading = () => false; export const RequestReading = () => null;`,
  '@/v2/parent/OrgCall': `export const OrgCallCard = () => null;`,
  '@/v2/parent/motion': `export const useWide = () => false;`,
  '@/v2/parent/TabRow': `export const TabRow = ({ children }) => children;`,
});

import * as React from 'react';
globalThis.React = React;

const baseReq = (over = {}) => ({
  id: 'r1',
  type: 'consultation',
  title: '[TEST] 친구 관계 상담',
  status: 'completed',
  status_label: '완료',
  next_action: null,
  updated_at: '2026-12-20T05:00:00Z',
  consult_start: '2026-12-18T05:30:00Z',
  ...over,
});

for (const tab of [false, true]) {
  const view = tab ? 'TabLine(내 요청)' : 'ReqLine(상담 목록)';

  test(`[TEST] M028 ${view}: 끝난 상담은 날짜와 방식(대면/화상)을 같이 보여 줘요`, () => {
    const inPerson = consultHtml({ r: baseReq({ consult_mode: 'in_person' }), start: '2026-12-18T05:30:00Z', over: false, showWhen: true, tab });
    assert.match(inPerson, /12-18 05:30/);
    assert.match(inPerson, /대면/);
    assert.doesNotMatch(inPerson, /화상/);

    const video = consultHtml({ r: baseReq({ consult_mode: 'video' }), start: '2026-12-19T06:00:00Z', over: false, showWhen: true, tab });
    assert.match(video, /12-19 06:00/);
    assert.match(video, /화상/);
    assert.doesNotMatch(video, /대면/);
  });

  test(`[TEST] M028 ${view}: 확정됐지만 지난 상담도 지난 상담 표시와 방식이 보여요`, () => {
    const past = consultHtml({ r: baseReq({ status: 'sent_or_booked', status_label: '예약 확정', consult_mode: 'video' }), start: '2026-12-10T01:00:00Z', over: true, showWhen: true, tab });
    assert.match(past, /지난 상담/);
    assert.match(past, /12-10 01:00/);
    assert.match(past, /화상/);
  });

  test(`[TEST] M028 ${view}: 취소된 상담도 마지막에 잡혀 있던 방식이 보여요`, () => {
    const cancelled = consultHtml({ r: baseReq({ status: 'rejected', status_label: '상담 취소됨', consult_start: null, consult_mode: 'in_person' }), start: null, over: false, showWhen: true, tab });
    assert.match(cancelled, /상담 취소됨/);
    assert.match(cancelled, /12-20 05:00/);
    assert.match(cancelled, /대면/);
    assert.doesNotMatch(cancelled, /화상/);
  });

  test(`[TEST] M028 ${view}: 선생님 확인 중인 예약 전 상담도 updated_at과 방식을 함께 남겨요`, () => {
    const waiting = consultHtml({ r: baseReq({ status: 'awaiting_review', status_label: '확인 중', next_action: null, consult_start: null, consult_mode: 'video' }), start: null, over: false, showWhen: true, tab });
    assert.match(waiting, /12-20 05:00/);
    assert.match(waiting, /화상/);
  });

  test(`[TEST] M028 ${view}: 방식이 없으면 가운뎃점이나 undefined가 남지 않아요`, () => {
    const none = consultHtml({ r: baseReq({ consult_mode: null }), start: '2026-12-18T05:30:00Z', over: false, showWhen: true, tab });
    assert.match(none, /12-18 05:30/);
    assert.doesNotMatch(none, /undefined|대면|화상/);
    assert.doesNotMatch(none, /·\s*<\/span>|·\s*$/);
  });
}

test('[TEST] M028 ReqLine(상담 목록): 시간 고르기 전 상담도 updated_at과 방식을 함께 남겨요', () => {
  const open = consultHtml({ r: baseReq({ status: 'needs_info', next_action: '시간을 골라 주세요', consult_start: null, consult_mode: 'video' }), start: null, over: false, showWhen: true, tab: false });
  assert.match(open, /12-20 05:00/);
  assert.match(open, /화상/);
});

test('[TEST] M028 RequestsV2 내가 할 일: 상담 방식(화상/대면)을 시각과 같이 보여 주고, 없거나 문의면 남기지 않아요', () => {
  globalThis.requestRows = [
    baseReq({ id: 'm-video', title: '[TEST] 화상 시간 고르기', status: 'needs_info', next_action: '시간을 골라 주세요', consult_start: null, consult_mode: 'video' }),
  ];
  const htmlVideo = requestsHtml();
  assert.match(htmlVideo, /내가 할 일/);
  assert.match(htmlVideo, /12-20 05:00 · 화상/);

  globalThis.requestRows = [
    baseReq({ id: 'm-person', title: '[TEST] 대면 시간 고르기', status: 'needs_info', next_action: '시간을 골라 주세요', consult_start: null, consult_mode: 'in_person' }),
  ];
  const htmlPerson = requestsHtml();
  assert.match(htmlPerson, /12-20 05:00 · 대면/);

  globalThis.requestRows = [
    baseReq({ id: 'm-none', title: '[TEST] 방식 미선택 상담', status: 'needs_info', next_action: '시간을 골라 주세요', consult_start: null, consult_mode: null }),
    baseReq({ id: 'm-inq', type: 'inquiry', title: '[TEST] 추가 정보 문의', status: 'needs_info', next_action: '정보를 더 알려 주세요', consult_start: null, consult_mode: 'video' }),
  ];
  const htmlNone = requestsHtml();
  assert.match(htmlNone, /12-20 05:00<\/span>/);
  assert.doesNotMatch(htmlNone, /화상|대면|undefined|·\s*<\/span>/);
});

test('[TEST] M011 ReviewsV2: 알림 확인 상세는 40자 preview 대신 전체 request_text를 보여 줘요', () => {
  const full = '[TEST] 오늘 병원 진료 때문에 10시 30분쯤 늦게 등원할 예정입니다.\n아침 식사는 집에서 하고 갑니다.';
  globalThis.reviews = [{
    id: 'rev-1',
    version: 1,
    kind: 'reply_draft',
    reason: '확인 필요',
    child_name: '하늘',
    request_preview: full.split('\n')[0].slice(0, 40),
    request_text: full,
    allowed_actions: ['confirm'],
    target: { work_type: 'inquiry', source_kind: 'request', source_id: 'req-1', card_id: null },
  }];
  const html = reviewHtml(['rev-1']);
  assert.match(html, /늦게 등원할 예정입니다\./);
  assert.match(html, /아침 식사는 집에서 하고 갑니다\./);
});

test('[TEST] M011 ReviewsV2: request_text가 없으면 기존 request_preview를 보여 줘요', () => {
  globalThis.reviews = [{
    id: 'rev-2',
    version: 1,
    kind: 'reply_draft',
    reason: '확인 필요',
    child_name: '하늘',
    request_preview: '[TEST] 예전 짧은 미리보기',
    allowed_actions: ['confirm'],
    target: { work_type: 'inquiry', source_kind: 'request', source_id: 'req-2', card_id: null },
  }];
  const html = reviewHtml(['rev-2']);
  assert.match(html, /\[TEST\] 예전 짧은 미리보기/);
});

test('[TEST] M110 docTitle: 같은 날짜 1월 시드 식단표 3건이 display_title로 구별돼요', () => {
  const titles = [
    '1월 오전 간식표 (1/04부터)',
    '1월 1주 점심 식단표·오후 간식 (1/04~1/08)',
    '1월 2주 점심 식단표·오후 간식 (1/11~1/15)',
  ].map((display_title) => docSummary({
    title: '식단표 · 1/4',
    display_title,
    doc_type: 'menu',
    effective_from: '2027-01-04',
  }));
  assert.deepEqual(titles.map((x) => x.title), [
    '1월 오전 간식표 (1/04부터)',
    '1월 1주 점심 식단표·오후 간식 (1/04~1/08)',
    '1월 2주 점심 식단표·오후 간식 (1/11~1/15)',
  ]);
  assert.deepEqual(titles.map((x) => x.kind), ['식단표 · 1/4', '식단표 · 1/4', '식단표 · 1/4']);
});
