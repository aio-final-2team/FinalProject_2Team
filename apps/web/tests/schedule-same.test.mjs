import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

/* 원 일정은 선생님·학부모가 같은 달력과 목록을 쓴다(12/29 성주) */
const { draw } = await fixture(`
  import React from 'react';
  import { renderToStaticMarkup } from 'react-dom/server';
  import { MemoryRouter } from 'react-router';
  import { EventRow, MonthCal, ScheduleList, useSchedule } from '@/v2/MonthCal';
  function Page({ first, tab }) {
    const s = useSchedule('2026-12-29', first);
    if (tab && s.tab !== tab) s.setTab(tab);
    return <><MonthCal s={s} /><ScheduleList s={s} fail={<p>실패</p>} rows={s.rows.map((e) => ({ e, node: <EventRow key={e.title} e={e} today="2026-12-29" to={'/n/' + e.document_id} /> }))} /></>;
  }
  export const draw = (items, props, checking = []) => { globalThis.cal = items; globalThis.checking = checking; return renderToStaticMarkup(<MemoryRouter><Page {...props} /></MemoryRouter>); };
`, {
  '@tanstack/react-query': `export const useQuery = ({ from, to }) => ({ data: { checking: globalThis.checking, closed_days: ['2026-12-25'], items: globalThis.cal.filter((e) => e.date <= to && (e.end_date ?? e.date) >= from) } });`,
  '@/api/staff': 'export const calendarQuery = (from, to) => ({ from, to });',
  '@/api/meals': 'export const addDays = (d, n) => new Date(Date.parse(d) + n * 864e5).toISOString().slice(0, 10);',
  '@/v2/WeekPlan': `export const DaySlide = ({ children }) => <div>{children}</div>;
    export const WeekTabs = ({ items, value }) => <nav>{items.map((t) => <i key={t.k} aria-selected={t.k === value}>{t.label}</i>)}</nav>;`,
});
const ev = (title, date, end_date = null) => ({ title, date, end_date, document_id: title, conflict: false, conflict_dates: [], sources: [], closed: false });
const items = [ev('소풍', '2026-11-05'), ev('발표회', '2026-12-10'), ev('방학', '2026-12-24', '2027-01-03'), ev('개학', '2027-01-04')];
const titles = (html) => [...html.matchAll(/href="\/n\/([^"]+)"/g)].map((m) => decodeURIComponent(m[1]));

test('처음에는 다가오는 일정을 가까운 순으로, 지난 일정은 최근 것부터 보여요', () => {
  const next = draw(items);
  assert.deepEqual(titles(next), ['방학', '개학']); /* 진행 중인 방학은 지난 일정이 아니에요 */
  assert.match(next, /방학.*1월 3일까지.*진행 중.*개학.*6일 뒤/);
  assert.deepEqual(titles(draw(items, { tab: 'past' })), ['발표회', '소풍']);
});

test('날짜를 골라 열면 그날 일정만, 달력에는 쉬는 날과 일정 수가 있어요', () => {
  const html = draw(items, { first: '2026-12-25' });
  assert.deepEqual(titles(html), ['방학']);
  assert.match(html, /aria-label="12월 25일 금요일, 쉬는 날, 일정 1개"/);
  assert.match(draw(items, { first: '2026-12-15' }), /이날은 일정이 없어요/);
});


test('[TEST] 서버가 구분한 같은 이름의 두 행사는 합치지 않고 확인 중인 행사는 날짜 없이 보여요', () => {
  const pair = ['a', 'b'].map(occasion => ({ ...ev('소풍', '2027-01-04'), document_id: occasion, occasion, conflict: true, conflict_dates: ['2027-01-04', '2027-01-05'] }));
  assert.deepEqual(titles(draw(pair)), ['a', 'b']);
  const html = draw([], undefined, [{ id: 'c', title: '재롱잔치' }]);
  assert.match(html, /role="status"><b>재롱잔치<\/b>: 원에서 날짜를 확인하고 있어요/);
  assert.doesNotMatch(html, /href="\/n\/|날짜 다름|스케줄 에이전트|가정통신문에서 읽은 일정이에요/);
});
