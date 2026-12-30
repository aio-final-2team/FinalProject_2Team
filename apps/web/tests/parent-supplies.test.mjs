import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { fixture } from './render.mjs';

const mocks = {
  '@/api/client': 'export const api = (url, init) => { globalThis.suppliesUrl = url; globalThis.suppliesSignal = init?.signal; return Promise.resolve({items: []}); };',
  '@tanstack/react-query': `export const useQuery = options => { globalThis.lastQuery = options; return globalThis.query; };
    export const useQueries = () => [{isPending: false, isError: false, data: globalThis.notes ?? []}];`,
  '@/api/feed': 'export const useAlbum = () => ({});',
  '@/api/classPhotos': 'export const useFamilyClassPhotos = () => ({}); export const onePerFile = (x) => x;',
  '@/api/meals': `export const allergyLine = a => a.answer === 'yes' ? a.item + ' 들어가요 · ' + a.foods.join(', ') : a.item + ' 아직 확인 안 됐어요 · ' + a.foods.join(', '); export const NO_MARK = '알레르기 표시 없음'; export const noMark = m => m.dishes.length > 0 && !m.dishes.some(d => d.numbers.length > 0); ` + 'export const useMeals = (from, to, child) => { globalThis.menuAsked = [from, to, child]; return globalThis.menu ?? {data: []}; };',
  '@/api/requests': 'export const useMyRequests = () => ({});',
  '@/api/staff': 'export const kstDate = () => "2026-12-29"; export const calendarQuery = () => ({}); export const useCalendar = () => ({}); export const kstDay = x => x; export const kstHm = x => x;',
  '@/components/AuthPhoto': 'export const AuthPhoto = () => null;',
  '@/domain/notes': 'export const itemLabel = x => x.label; export const noMd = s => s.replace(/\\*\\*/g, "");',
  '@/v2/parent/data': 'export const md = s => `${Number(s.slice(5,7))}월 ${Number(s.slice(8))}일`; export const notesOn = () => ({}); export const useBus = () => ({});',
  '@/v2/parent/Todo': 'export const ConsultLine=()=>null; export const ReqLine = () => null;',
  'react-router': 'export const Link = ({children}) => <a>{children}</a>;',
};
const { Found, SuppliesFound, suppliesText, remainingLine } = await fixture(`export { Found, SuppliesFound, suppliesText, remainingLine } from '@/v2/parent/BuddyFound';`, mocks);
const props = {look: {what: 'supplies', from: '2027-01-07', to: '2027-01-07', need: '2027-01-07'}, child: {id: 'own-child'}, name: '[TEST]', onAsk() {}};
const render = Component => renderToStaticMarkup(createElement(Component, props));

test('[TEST] 앞날 준비물은 제목과 표시를 뺀 원문, 전날 재확인을 보여 줘요', async () => {
  globalThis.query = {isPending: false, data: {items: [{document_title: '[TEST] 1월 일정', lines: ['1/04~1/08 겨울 생활', '- **물통**·__원 가방__']}]}};
  const html = render(Found);
  assert.match(html, /1월 7일\(목\) 준비물은 이렇게 안내했어요\./);
  assert.match(html, /<b>\[TEST\] 1월 일정<\/b>/);
  assert.match(html, /물통·원 가방/);
  assert.match(html, /전날 알림장에서 한 번 더 확인해 주세요\./);
  assert.doesNotMatch(html, /아직 기록이 없는 날|\*\*|__|- 물통/);
  const originalTimeout = AbortSignal.timeout;
  let deadline;
  AbortSignal.timeout = ms => { deadline = ms; return originalTimeout(ms); };
  try { await globalThis.lastQuery.queryFn(); } finally { AbortSignal.timeout = originalTimeout; }
  assert.equal(deadline, 45_000);
  assert.equal(globalThis.suppliesSignal.aborted, false);
  assert.equal(globalThis.suppliesUrl, '/api/v1/children/own-child/supplies?date=2027-01-07');
  assert.equal(suppliesText('  - **물통**·__가방__'), '물통·가방');
});

test('[TEST] 자료 조회 중·빈 자료·실패를 구별해요', () => {
  globalThis.query = {isPending: true};
  assert.match(render(SuppliesFound), /통신문과 일정표를 찾고 있어요\./);
  globalThis.query = {isPending: false, data: {items: []}};
  assert.match(render(SuppliesFound), /1월 7일\(목\) 준비물은 통신문과 일정표에 아직 없어요\./);
  assert.match(render(SuppliesFound), /선생님께 묻기/);
  globalThis.query = {isPending: false, isError: true};
  assert.match(render(SuppliesFound), /지금은 찾지 못했어요\. 잠시 뒤 다시 물어봐 주세요\./);
  assert.doesNotMatch(remainingLine({what: 'supplies', reason: 'future'}), /아직 기록이 없는 날/);
});

test('[TEST] 오늘 알림장에 준비물 줄이 있으면 자료를 찾지 않고 알림장을 보여 줘요', () => {
  const today = {...props, look: {...props.look, from: '2026-12-29', to: '2026-12-29', need: '2026-12-29'}};
  globalThis.notes = [{child_id: 'own-child', content: {items: [{key: 'supplies', value: '알림장의 물통'}]}}];
  globalThis.query = {isPending: false, data: {items: []}};
  const html = renderToStaticMarkup(createElement(Found, today));
  assert.match(html, /알림장의 물통/);
  assert.doesNotMatch(html, /통신문과 일정표/);
  globalThis.notes = [];
  assert.match(renderToStaticMarkup(createElement(Found, today)), /통신문과 일정표에 아직 없어요/);
});

test('[TEST] 내일 가져갈 준비물이 오늘 알림장에 있으면 알림장을 먼저 보여 줘요', () => {
  const tomorrow = {...props, look: {...props.look, from: '2026-12-29', to: '2026-12-29', need: '2026-12-30'}};
  globalThis.notes = [{child_id: 'own-child', content: {items: [{key: 'supplies', value: '내일 수건을 챙겨 주세요.'}]}}];
  globalThis.query = {isPending: false, data: {items: [{document_title: '통신문', lines: ['물통']}]}};
  const html = renderToStaticMarkup(createElement(Found, tomorrow));
  assert.match(html, /내일 수건을 챙겨 주세요/);
  assert.doesNotMatch(html, /전날 알림장에서|통신문/);
  globalThis.notes = [];
});

test('[TEST] 앞날 급식은 알림장이 없어도 식단표의 음식과 알레르기 재료로 답해요', () => {
  const dish = (name, numbers = [], names = {}) => ({name, marks: '', numbers, names});
  const day = {date: '2027-01-05', missing: ['오전 간식'], meals: [{meal: '점심', dishes: [dish('보리밥'), dish('미역국', [5, 6], {5: '대두', 6: null})]}, {meal: '오후 간식', dishes: [dish('고구마')]}]};
  const ask = (from, to = from) => renderToStaticMarkup(createElement(Found, {...props, look: {what: 'meal', from, to}}));
  globalThis.notes = []; globalThis.query = {isPending: false};
  globalThis.menu = {data: [day], isPending: false, isError: false};
  const html = ask('2027-01-05');
  assert.deepEqual(globalThis.menuAsked, ['2027-01-05', '2027-01-05', 'own-child']);
  assert.match(html, /1월 5일 식단표에 이렇게 적혀 있어요\./);
  assert.match(html, /점심 · 보리밥, 미역국\(대두·6번 원에 확인 중\)/);
  assert.match(html, /오후 간식 · 고구마<\/span><span>오후 간식 · 알레르기 표시 없음<\/span>/);
  assert.equal(html.match(/알레르기 표시 없음/g).length, 1);
  assert.match(html, /오전 간식 · 원에 확인 중이에요/);
  globalThis.menu = {data: [], isPending: false, isError: false};
  assert.match(ask('2027-01-05'), /1월 5일 식단은 알림장과 식단표에 없어요\./);
  globalThis.menu = {data: [], isPending: false, isError: true};
  assert.match(ask('2027-01-05'), /식단을 다 불러오지 못했어요/);
  globalThis.notes = [{child_id: 'own-child', content: {items: [{key: 'meal', value: '알림장 식단'}]}}];
  globalThis.menu = {data: [{...day, date: '2026-12-29'}], isPending: false, isError: false};
  const today = ask('2026-12-29');
  assert.match(today, /알림장 식단/);
  assert.doesNotMatch(today, /보리밥/);
  globalThis.notes = undefined; globalThis.menu = undefined;
});
