import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { fixture } from './render.mjs';

const { default: AskV2 } = await fixture(`export { default } from '@/v2/live/AskV2';`, {
  '@tanstack/react-query': 'export const useQuery = ({ queryKey, enabled }) => ({ data: enabled && queryKey[0] === "ask-cards" ? globalThis.__cards : queryKey[0] === "v2-card" ? globalThis.__detail : undefined, isFetching: false, isLoading: queryKey[0] === "v2-card" && !globalThis.__detail, isError: false, isSuccess: true }); export const useQueryClient = () => ({ invalidateQueries: () => {} });',
  '@/api/client': 'export class ApiError extends Error {}; export const api = () => new Promise(() => {});',
  '@/api/requests': 'export const useAiAnswered = () => ({ data: globalThis.__answered ?? [] }); export const useRequest = () => ({ data: globalThis.__answerDetail }); export const slotLabel = () => "12월 30일 10:00 ~ 10:30"; export const TYPE_LABEL = {};',
  '@/api/reviews': 'export const useFollowups = () => ({ mixed: globalThis.__asks, cardOf: (r) => globalThis.__of[r.id], loading: false }); export const useMyConsultation = () => ({ data: globalThis.__mine ?? null }); export const useReviewList = () => ({ data: globalThis.__reviews ?? [] });',
  '@/api/staff': 'export const useStaffAsk = () => ({});',
  '@/app/session': 'export const useSession = () => ({ user: { id: "t" } });',
  '@/components/Toast': 'export const useToast = () => () => {};',
  '@/v2/live/ActionCards': 'export const ActionCards = () => null;',
  '@/v2/live/AskV2.css': '',
  '@/v2/live/Icons': 'export const Chev = () => null; export const Send = Chev;',
  '@/v2/live/OnState': 'export const Facts = () => null;',
  '@/v2/live/media': 'export const useClassId = () => "c"; export const useKids = () => ({}); export const thisWeek = () => ({ today: "2026-12-28" }); export const EvidenceChips = () => null;',
});
const ask = (n, type = 'consultation') => ({ id: `r${n}`, request_preview: n === 9 ? null : `부탁 ${n}`, child_name: '나래', target: { work_type: type } });
const show = (cards, asks, { detail, mine, reviews, answered, answerDetail } = {}) => {
  globalThis.window = globalThis;
  globalThis.sessionStorage = { getItem: (k) => k.endsWith('.at') ? null : JSON.stringify([{ id: 1, q: '상담 요청 확인해 줘', tasks: ['consult'] }]) };
  globalThis.__cards = cards; globalThis.__asks = asks;
  globalThis.__of = Object.fromEntries(asks.map((r) => [r.id, { id: `card-${r.id}`, request_type: 'inquiry' }]));
  globalThis.__detail = detail; globalThis.__mine = mine; globalThis.__reviews = reviews;
  globalThis.__answered = answered; globalThis.__answerDetail = answerDetail;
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

test('담당 상담은 대화 카드에서 시간을 고르고, 이미 보낸 안내 문구도 보여요', () => {
  const slots = { id: 'c0', kind: 'consult_slots', child_name: '하늘', title: '' };
  const detail = { card: { version: 2, status: 'pending', kind: 'consult_slots', my_turn: true, assignee: { role: 'teacher' } }, request: { status: 'awaiting_review' }, parent_choices: [{ slot_id: 7, period: { start: '', end: '' }, room: '상담실' }] };
  const answered = [{ id: 'a1', child_name: '나래', title: '결제 문의', type: 'inquiry' }];
  const answerDetail = { messages: [{ sender_type: 'agent', body: '원장님께 문의해 주세요.' }] };
  const html = show([slots], [], { detail, mine: 1, reviews: [], answered, answerDetail });
  assert.match(html, /보호자가 고른 상담 시간/);
  assert.match(html, /12월 30일 10:00 ~ 10:30/);
  assert.match(html, /이 시간으로 확정/);
  assert.match(html, /AI가 보낸 답변: 원장님께 문의해 주세요/);
  assert.doesNotMatch(show([slots], [], { detail, mine: 1, reviews: [{ target: { card_id: 'c0' } }] }), /이 시간으로 확정/);
});
