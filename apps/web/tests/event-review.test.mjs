import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

/* 자료에서 옮긴 일정은 원문 줄과 견줘 사람이 확인하고(4-2), 엇갈린 행사는 학부모에게 날짜 없이 보인다(4-4). */
const query = 'export const useQueryClient = () => ({ invalidateQueries() {} }); export const useMutation = ({ mutationFn }) => { globalThis.save = mutationFn; return { mutate() {} }; };';
const { draw, overview } = await fixture(`
  import { renderToStaticMarkup } from 'react-dom/server';
  import { MemoryRouter } from 'react-router';
  import { EventReview } from '@/components/EventReview';
  import { OverviewPage } from '@/features/director/OverviewPage';
  export const draw = (review, role = 'director', rooms = []) => { globalThis.role = role; globalThis.doc = { id: 'doc', event_review: review, classroom_ids: rooms }; return renderToStaticMarkup(<EventReview id="doc" />); };
  export const overview = (tasks) => { globalThis.tasks = tasks; return renderToStaticMarkup(<MemoryRouter><OverviewPage /></MemoryRouter>); };
`, {
  '@/api/client': 'export class ApiError extends Error {}; export const api = (path, init) => { (globalThis.sent ??= []).push([init.method, path, init.body && JSON.parse(init.body)]); };',
  '@/api/documents': 'export const useDocument = () => ({ data: globalThis.doc });',
  '@/api/overview': 'export const useOverview = () => ({ data: { document_tasks: globalThis.tasks, reassignments: [], eval: [] } });',
  '@/api/orgPhone': 'export const useOrgPhone = () => ({ data: undefined });', '@/api/care': 'export const useCareRequests = () => ({ data: [] }); export const careByDay = () => ({ now: [], past: [], next: [] });', '@/api/cards': 'export const useCards = () => ({ data: [] }); export const useAllCards = () => [];', '@/api/staff': 'export const useTeachers = () => ({ data: [] });',
  '@/app/session': 'export const useSession = () => ({ role: globalThis.role });',
  '@/components/StateView': 'export const StateView = () => null;', '@/components/QueryState': 'export const QueryState = ({ children }) => <>{children}</>;',
  '@/components/ScreenTop': 'export const ScreenTop = () => null;', '@/components/Icon': 'export const Icon = () => null;',
  '@/features/teacher/UploadSheet': 'export const UploadSheet = () => null;',
  '@tanstack/react-query': query,
});
const row = (more) => ({ id: 'r', status: 'pending', title: '재롱잔치', date: '2026-12-18', end_date: null, closed: false, kind: 'event',
  quote: '재롱잔치는 12월 18일(금)', reason: null, weekdays: [], last_date: null, conflict: false, missing: false, before: null, ...more });
const ready = (...rows) => ({ state: 'ready', rows });

test('원문 줄 옆에 이름·날짜·종류를 보이고, 여럿이면 한 번에 확인해요', async () => {
  const html = draw(ready(row(), row({ id: 's', title: '방학', closed: true, kind: 'period', date: '2026-12-24', end_date: '2027-01-03' }),
    row({ id: 'c', title: '소풍', conflict: true }), row({ id: 'u', title: '졸업식', status: 'unread', reason: '날짜와 요일이 달력과 맞지 않아요' })));
  assert.match(html, /재롱잔치<\/b>.*모이는 날.*12월 18일 금요일.*원문 · 재롱잔치는 12월 18일\(금\).*맞아요.*고치기.*일정이 아니에요/);
  assert.match(html, /방학<\/b>.*쉬는 날.*12월 24일 목요일~1월 3일 일요일.*쉬는 날로 정하기/);
  assert.match(html, /소풍.*위에서 맞는 쪽을 골라 주세요.*졸업식.*날짜와 요일이 달력과 맞지 않아요/);
});

test('한꺼번에 확인하는 단추는 쉬는 날·엇갈린 줄·날짜가 분명하지 않은 줄을 빼요', () => {
  const plain = [row(), row({ id: 'd', title: '소풍' })], shut = row({ id: 's', title: '제헌절', closed: true, kind: 'period' });
  assert.match(draw(ready(...plain)), /확인 전 2개 모두 맞아요/);
  assert.match(draw(ready(...plain, shut, row({ id: 'c', conflict: true }), row({ id: 'u', status: 'unread' }),
    row({ id: 'b', before: { event_id: 'old', date: '2026-12-17', end_date: null, closed: true } }))), /쉬는 날로 정하기.*쉬는 날 말고 2개 모두 맞아요/);
  assert.doesNotMatch(draw(ready(row(), shut)), /모두 맞아요/);
});

test('선생님은 쉬는 날을 정하지 못해요', () => {
  const html = draw(ready(row({ title: '방학', closed: true, kind: 'period' })), 'teacher');
  assert.match(html, /쉬는 날은 원장님이 정해요/);
  assert.doesNotMatch(html, /<button/);
});

test('새 판에서 바뀐 날은 확인한 일정을 옮기고, 없어진 일정은 둘지 지울지 물어요', async () => {
  const before = { event_id: 'old', date: '2026-12-17', end_date: null, closed: false };
  assert.match(draw(ready(row({ before }))), /12월 17일 목요일 → 12월 18일 금요일로 바뀌었어요/);
  assert.match(draw(ready(row({ status: 'confirmed', missing: true }))), /새 자료에는 없어요.*그대로 둬요.*지워요/);
  assert.match(draw(ready(row({ status: 'confirmed' }))), /확인했어요/);
  globalThis.sent = [];
  await globalThis.save({ add: [{ document_id: 'doc', replaces: before }] });
  await globalThis.save({ remove: 'r' });
  assert.deepEqual(globalThis.sent, [['POST', '/api/v1/calendar/events', { document_id: 'doc', replaces: before }],
    ['DELETE', '/api/v1/calendar/events/r', undefined]]);
});

test('매주 하는 일은 한 줄이고, 옮긴 일정이 없으면 칸을 만들지 않아요', () => {
  assert.match(draw(ready(row({ weekdays: ['화'], last_date: '2026-12-29' }))), /12월 18일 금요일~12월 29일 화요일 매주 화/);
  assert.match(draw({ state: 'reading', rows: [] }), /일정을 옮기는 중이에요/);
  assert.equal(draw({ state: 'empty', rows: [] }) + draw({ state: 'failed', rows: [] }) + draw(null), '');
});

test('원장 할 일은 쉬는 날부터 물어요', () => {
  const task = { id: 'doc', title: '[TEST] 규정집', what: null };
  const html = overview([{ ...task, kind: 'closed', what: '개원기념일', date: '2026-12-25', end_date: null }, { ...task, kind: 'events' }, { ...task, kind: 'retry' }]);
  assert.match(html, /12월 25일 금요일을 쉬는 날로 정할까요\?.*개원기념일 · \[TEST\] 규정집.*자료에 적힌 일정을 확인해 주세요.*자료를 다시 읽어야 해요/);
});


test('이관 전 옛 물음의 설명은 다시 읽기 문구에 덮이지 않아요', () => {
  const html = overview([{ id: 'doc', title: '[TEST] 옛 자료', kind: 'retry', what: '장부로 옮기기 전 원문을 확인해 주세요' }]);
  assert.match(html, /장부로 옮기기 전 원문을 확인해 주세요/);
});

test('[TEST] 못 읽은 쪽과 일부 그림을 덮은 쪽을 따로 알려요', () => {
  const html = draw({ state: 'empty', rows: [], unread_pages: [2], partial_pages: [3] });
  assert.match(html, /2쪽은 못 읽었어요\. 원문을 보고 확인해 주세요\./);
  assert.match(html, /3쪽은 그림 일부를 못 읽었어요\. 원문을 보고 확인해 주세요\./);
});

test('선생님은 확인 전 줄을 확인하고, 확인했던 원 전체 일정이 바뀐 줄은 원장님께 맡겨요', () => {
  const before = { event_id: 'old', date: '2026-12-17', end_date: null, closed: false };
  const plain = [row(), row({ id: 'd', title: '소풍' })];
  assert.match(draw(ready(...plain), 'teacher'), /맞아요.*고치기.*일정이 아니에요.*확인 전 2개 모두 맞아요/);
  const moved = draw(ready(row({ before })), 'teacher');
  assert.match(moved, /전에 확인한 원 전체 일정이 바뀌었어요\. 원장님이 정해요/);
  assert.doesNotMatch(moved, /<button/);
  assert.match(draw(ready(...plain, row({ id: 'b', before })), 'teacher'), /확인 전 2개 모두 맞아요/);
  assert.match(draw(ready(row({ before })), 'teacher', ['room']), /맞아요.*고치기/);
  const gone = draw(ready(row({ status: 'confirmed', missing: true })), 'teacher');
  assert.match(gone, /그대로 둬요/);
  assert.doesNotMatch(gone, /지워요|고치기/);
});
