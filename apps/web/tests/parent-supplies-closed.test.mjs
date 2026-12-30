import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { fixture } from './render.mjs';

const mocks = {
  '@/api/client': 'export const api = () => Promise.resolve({items: []});',
  '@tanstack/react-query': `export const useQuery = options => { globalThis.lastQuery = options; return globalThis.query; };
    export const useQueries = () => [{isPending: false, isError: false, data: globalThis.notes ?? []}];`,
  '@/api/feed': 'export const useAlbum = () => ({});',
  '@/api/classPhotos': 'export const useFamilyClassPhotos = () => ({}); export const onePerFile = (x) => x;',
  '@/api/meals': 'export const allergyLine = () => ""; export const NO_MARK = ""; export const noMark = () => false; export const useMeals = () => ({data: []});',
  '@/api/requests': 'export const useMyRequests = () => ({});',
  '@/api/staff': 'export const kstDate = () => "2026-12-30"; export const calendarQuery = () => ({}); export const useCalendar = () => ({}); export const kstDay = x => x; export const kstHm = x => x;',
  '@/components/AuthPhoto': 'export const AuthPhoto = () => null;',
  '@/domain/notes': 'export const itemLabel = x => x.label; export const noMd = s => s.replace(/\\*\\*/g, "");',
  '@/v2/parent/data': 'export const md = s => `${Number(s.slice(5,7))}월 ${Number(s.slice(8))}일`; export const notesOn = () => ({}); export const useBus = () => ({});',
  '@/v2/parent/Todo': 'export const ConsultLine=()=>null; export const ReqLine = () => null;',
  'react-router': 'export const Link = ({children}) => <a>{children}</a>;',
};
const { SuppliesFound, remainingLine } = await fixture(`export { SuppliesFound, remainingLine } from '@/v2/parent/BuddyFound';`, mocks);
const props = { look: { what: 'supplies', from: '2026-12-30', to: '2026-12-30', need: '2026-12-31' }, child: { id: 'own-child' }, name: '[TEST]', onAsk() {} };
const render = (extra = {}) => renderToStaticMarkup(createElement(SuppliesFound, { ...props, ...extra }));

test('[TEST] 방학·쉬는 날이면 쉬는 날을 먼저 말하고 다음 등원일 준비물을 안내해요', () => {
  globalThis.query = {
    isPending: false,
    data: {
      date: '2026-12-31',
      closed: true,
      closed_name: '겨울방학',
      next_school_day: '2027-01-04',
      items: [{ document_title: '[TEST] 1월 가정통신문', lines: ['물통·실내화'] }],
    },
  };
  const html = render();
  assert.match(html, /12월 31일\(목\)은 원이 쉬는 날이에요\(겨울방학\)\. 다음 등원일인 1월 4일\(월\) 준비물은 이렇게 안내했어요\./);
  assert.match(html, /물통·실내화/);
  assert.doesNotMatch(html, /전날 알림장에서/);
});

test('[TEST] 쉬는 날이고 다음 등원일 준비물이 아직 없으면 쉬는 날·다음 등원일과 선생님께 묻기를 보여 줘요', () => {
  globalThis.query = {
    isPending: false,
    data: { date: '2026-12-31', closed: true, next_school_day: '2027-01-04', items: [] },
  };
  const html = render();
  assert.match(html, /12월 31일\(목\)은 원이 쉬는 날이에요\. 다음 등원일은 1월 4일\(월\)이고, 준비물은 통신문과 일정표에 아직 없어요\./);
  assert.match(html, /선생님께 묻기/);
});

test('[TEST] 원이 쉬는 날을 확인 중이면 단정하지 않고 확인 중이라고 안내해요', () => {
  globalThis.query = {
    isPending: false,
    data: { date: '2026-12-31', checking: true, items: [{ document_title: '[TEST] 1월 안내', lines: ['물통'] }] },
  };
  const withItems = render();
  assert.match(withItems, /12월 31일\(목\)이 쉬는 날인지는 원에서 확인 중이에요\. 등원하는 날이라면 아래 준비물을 참고해 주세요\./);
  assert.doesNotMatch(withItems, /전날 알림장에서|원이 쉬는 날이에요/);

  globalThis.query = { isPending: false, data: { date: '2026-12-31', checking: true, items: [] } };
  const empty = render();
  assert.match(empty, /12월 31일\(목\)이 쉬는 날인지는 원에서 확인 중이에요\. 확인된 준비물 안내도 아직 없어요\./);
  assert.match(empty, /선생님께 묻기/);
});

test('[TEST] 요청일은 쉬는 날이지만 다음 등원일이 확인 중이면 단정하지 않아요', () => {
  globalThis.query = {
    isPending: false,
    data: { date: '2026-12-31', closed: true, closed_name: '겨울방학', checking: true, items: [] },
  };
  const html = render();
  assert.match(html, /12월 31일\(목\)은 원이 쉬는 날이에요\(겨울방학\)\. 다음 등원일은 원에서 일정을 확인 중이에요\./);
  assert.match(html, /선생님께 묻기/);
});

test('[TEST] #10: 31일 넘게 먼 개학일 준비물 질문은 날짜를 다시 묻지 않고 31일 한도를 안내해요', () => {
  const line = remainingLine({ what: 'supplies', from: '2027-02-02', to: '2027-02-02', reason: 'future' });
  assert.match(line, /준비물 2월 2일/);
  assert.match(line, /31일 뒤까지만/);
  assert.doesNotMatch(line, /날짜를 알려 주세요/);
});
