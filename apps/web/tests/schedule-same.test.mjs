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
  export const draw = (items, props) => { globalThis.cal = items; return renderToStaticMarkup(<MemoryRouter><Page {...props} /></MemoryRouter>); };
`, {
  '@tanstack/react-query': `export const useQuery = ({ from, to }) => ({ data: { closed_days: ['2026-12-25'], items: globalThis.cal.filter((e) => e.date <= to && (e.end_date ?? e.date) >= from) } });`,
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
