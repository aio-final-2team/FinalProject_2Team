import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

/* 홈: 보호자가 답할 요청이 '아직'·'없어요'만 있는 칸보다 아래로 내려가지 않아요(12/29 #740). 하원·투약 칸은 늘 보여요. */
const { draw } = await fixture(`
  import { renderToStaticMarkup } from 'react-dom/server';
  import { MemoryRouter } from 'react-router';
  import { TodayTodo } from '@/v2/parent/Todo';
  export const draw = (items, noted) => { globalThis.reqs = items; return renderToStaticMarkup(<MemoryRouter><TodayTodo noted={noted} note={<h2>오늘 알림장</h2>} /></MemoryRouter>); };
`, {
  '@/api/requests': `export const TYPE_LABEL = { consultation: '상담', pickup: '하원', medication: '투약' }; export const reqTitle = (t) => t; export const useRequest = () => ({});`,
  '@/api/orgPhone': 'export const useOrgPhone = () => ({ data: undefined });',
  '@/api/account': 'export const RELATION_LABEL = {};',
  '@/api/staff': `export const kstDate = () => '2026-12-29'; export const kstDay = (d) => d.slice(0, 10); export const useCalendar = () => ({}); export const useChecking = () => [];`,
  '@/v2/parent/ParentV2Layout': 'export const Ic = {};',
  '@/v2/parent/data': `export const isOpen = (r) => r.status !== 'completed' && r.status !== 'rejected'; export const when = (x) => x; export const consultStart = () => null;
    export const useChild = () => ({ child: undefined, kids: [] });
    export const useTodayRequests = () => ({ actNow: globalThis.reqs.filter((r) => r.next_action), items: globalThis.reqs, reqs: {} });`,
  '@/v2/parent/BState': 'export const BState = () => null;',
});
const ask = { id: 'c', type: 'consultation', status: 'needs_info', status_label: '시간을 골라 주세요', next_action: '상담 시간을 골라 주세요', title: '[TEST] 상담', updated_at: '2026-12-29T09:00' };
const care = { id: 'p', type: 'pickup', status: 'received', status_label: '확인 대기', title: '[TEST] 하원', care_date: '2026-12-29', updated_at: '2026-12-29T09:00' };
const order = (html) => {
  /* 넓은 화면에서만 보이는 빈 요청 칸은 폰 순서 검사에서 제외한다. */
  const mobile = html.replace(/<section\b[^>]*class="[^"]*h-req-empty-wide[^"]*"[^>]*>[\s\S]*?<\/section>/g, '');
  return [...mobile.matchAll(/오늘 알림장|오늘 하원·투약|확인할 요청/g)].map((m) => m[0]);
};

test('알림장이 아직 없으면 확인할 요청이 맨 위예요', () => assert.deepEqual(order(draw([ask], false)), ['확인할 요청', '오늘 알림장', '오늘 하원·투약']));
test('알림장이 왔고 하원·투약이 비었으면 그 사이예요', () => assert.deepEqual(order(draw([ask], true)), ['오늘 알림장', '확인할 요청', '오늘 하원·투약']));
test('오늘 하원·투약이 있으면 그대로 그 아래예요', () => assert.deepEqual(order(draw([ask, care], true)), ['오늘 알림장', '오늘 하원·투약', '확인할 요청']));
test('요청이 없으면 폰에는 빈 요청 칸을 숨기고 하원·투약 칸은 남아요', () => {
  const html = draw([], false);
  assert.deepEqual(order(html), ['오늘 알림장', '오늘 하원·투약']);
  assert.match(html, /h-req-empty-wide/); // 넓은 화면에서는 빈 요청 칸을 유지한다.
});
