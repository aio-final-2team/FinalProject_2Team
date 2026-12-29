import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { fixture } from './render.mjs';

const { default: AskV2 } = await fixture(`export { default } from '@/v2/live/AskV2';`, {
  '@tanstack/react-query': 'export const useQuery = ({ queryKey, enabled }) => ({ data: enabled && queryKey[0] === "ask-cards" ? globalThis.__cards : undefined, isFetching: false, isError: false, isSuccess: true });',
  '@/api/client': 'export const api = () => new Promise(() => {});',
  '@/api/reviews': 'export const useFollowups = () => ({ mixed: globalThis.__asks, cardOf: (r) => globalThis.__of[r.id], loading: false });',
  '@/api/staff': 'export const useStaffAsk = () => ({});',
  '@/app/session': 'export const useSession = () => ({ user: { id: "t" } });',
  '@/v2/live/ActionCards': 'export const ActionCards = () => null;',
  '@/v2/live/AskV2.css': '',
  '@/v2/live/Icons': 'export const Chev = () => null; export const Send = Chev;',
  '@/v2/live/OnState': 'export const Facts = () => null;',
  '@/v2/live/media': 'export const useClassId = () => "c"; export const useKids = () => ({}); export const thisWeek = () => ({ today: "2026-12-28" }); export const EvidenceChips = () => null;',
});
const ask = (n, type = 'consultation') => ({ id: `r${n}`, request_preview: n === 9 ? null : `부탁 ${n}`, child_name: '나래', target: { work_type: type } });
const show = (cards, asks) => {
  globalThis.window = globalThis;
  globalThis.sessionStorage = { getItem: (k) => k.endsWith('.at') ? null : JSON.stringify([{ id: 1, q: '상담 요청 확인해 줘', tasks: ['consult'] }]) };
  globalThis.__cards = cards; globalThis.__asks = asks;
  globalThis.__of = Object.fromEntries(asks.map((r) => [r.id, { id: `card-${r.id}`, request_type: 'inquiry' }]));
  return renderToStaticMarkup(createElement(MemoryRouter, null, createElement(AskV2)));
};

test('문의에 섞인 상담 부탁도 찾아서 그 글을 열어요', () => {
  const html = show([], [ask(1)]);
  assert.match(html, /나래 보호자 글에 상담 부탁이 있어요\./);
  assert.match(html, /href="\/teacher\/inbox\/card-r1".*“부탁 1”.*문의와 상담이 함께 왔어요/);
  assert.doesNotMatch(show([], [ask(9)]), /“/);
  assert.doesNotMatch(html, /상담 요청은 없어요|준비했어요|자료를 확인했어요|무엇을 도와드릴까요/);
});

test('여러 건이면 세 줄까지 바로 열고 나머지는 받은함으로 가요', () => {
  const slots = { id: 'c0', kind: 'consult_slots', child_name: '하늘', title: '' };
  const two = show([slots], [ask(1)]);
  assert.match(two, /href="\/teacher\/inbox\/c0"/);
  assert.match(two, /href="\/teacher\/inbox\/card-r1"/);
  assert.doesNotMatch(two, /받은함에서 더 보기/);
  const five = show([slots], [1, 2, 3, 4].map((n) => ask(n)));
  assert.match(five, /보호자 글 5건에 상담으로 확인할 일이 있어요\. 어떤 글부터 볼까요\?/);
  assert.match(five, /나래 보호자 · 문의와 상담이 함께 왔어요/); /* 아이가 여럿이면 누구 글인지 적는다 */
  assert.equal(five.match(/href="\/teacher\/inbox\/[^"]+"/g).length, 3);
  assert.match(five, /href="\/teacher\/inbox"[^>]*>받은함에서 더 보기/);
  assert.doesNotMatch(five, />(보내기|확정|상담으로 이어 가기)</);
});

test('섞인 부탁이 상담이 아니거나 하나도 없으면 없다고 말해요', () => {
  for (const asks of [[], [ask(1, 'inquiry')]]) assert.match(show([], asks), /지금 확인할 상담 요청은 없어요/);
});
