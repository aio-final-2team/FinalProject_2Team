import assert from 'node:assert/strict';
import test from 'node:test';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { fixture } from './render.mjs';

const { default: AskV2 } = await fixture(`export { default } from '@/v2/live/AskV2';`, {
  '@tanstack/react-query': `export const useQuery = ({ queryKey, enabled }) => ({
    data: !enabled ? undefined : queryKey[0] === "ask-cards" ? globalThis.__cards : queryKey[0] === "ask-consult-requests" ? globalThis.__consults : undefined,
    isFetching: false, isError: false, isSuccess: true,
  });`,
  '@/api/client': 'export const api = () => new Promise(() => {});',
  '@/api/reviews': 'export const useFollowups = () => ({ mixed: globalThis.__asks ?? [], cardOf: (r) => globalThis.__of?.[r.id], loading: false });',
  '@/api/staff': 'export const useStaffAsk = () => ({});',
  '@/app/session': 'export const useSession = () => ({ user: { id: "t" } });',
  '@/v2/live/ActionCards': 'export const ActionCards = () => null;',
  '@/v2/live/AskV2.css': '',
  '@/v2/live/Icons': 'export const Chev = () => null; export const Send = Chev;',
  '@/v2/live/OnState': 'export const Facts = () => null;',
  '@/v2/live/media': 'export const useClassId = () => "c"; export const useKids = () => ({}); export const thisWeek = () => ({ today: "2026-12-30" }); export const EvidenceChips = () => null;',
});

const show = ({ cards = [], consults = [], asks = [] }) => {
  globalThis.window = globalThis;
  globalThis.sessionStorage = {
    getItem: (k) => (k.endsWith('.at') ? null : JSON.stringify([{ id: 1, q: '지금 확인할 상담 요청 보여줘', tasks: ['consult'] }])),
  };
  globalThis.__cards = cards;
  globalThis.__consults = consults;
  globalThis.__asks = asks;
  globalThis.__of = Object.fromEntries(asks.map((r) => [r.id, { id: `card-${r.id}`, request_type: 'inquiry' }]));
  return renderToStaticMarkup(createElement(MemoryRouter, null, createElement(AskV2)));
};

const req = (id, child, waiting_state, extra = {}) => ({
  id,
  type: 'consultation',
  title: `${child || '보호자'} 상담 요청`,
  status: waiting_state === 'choosing_slots' || waiting_state === 'waiting_parent' ? 'needs_info'
    : waiting_state === 'director_review' ? 'escalated'
      : waiting_state === 'on_hold' ? 'on_hold'
        : waiting_state === 'assigning' ? 'classified'
          : waiting_state === 'other_teacher' ? 'awaiting_review' : 'assigned',
  status_label: '학부모 응답 대기',
  child_name: child,
  waiting_state,
  ...extra,
});

test('[TEST] 할 일은 없고 보호자가 시간 고르는 중인 상담이 있으면 사실대로 알리고 그 상담을 열어요', () => {
  const html = show({ consults: [req('req-gaon', '가온', 'choosing_slots')] });
  assert.match(html, /지금 확인할 상담 요청은 없어요\./);
  assert.match(html, /가온 보호자가 시간을 고르는 중이에요\./);
  assert.match(html, /aria-label="기다리는 중인 상담"/);
  assert.match(html, /기다리는 중인 상담/);
  assert.match(html, /href="\/teacher\/consults\/req-gaon".*가온 상담.*보호자가 시간을 고르는 중/);
  assert.doesNotMatch(html, /aria-label="상담"/);
  assert.doesNotMatch(html, /확정해 주세요/);
});

test('[TEST] 되물어 보호자 답 기다림·원장 확인 중·보류·담당 배정·후보 생성·다른 선생님 담당도 각각 사실대로 보여 줘요', () => {
  const cases = [
    [req('r1', '가온', 'waiting_parent'), /가온 보호자 답을 기다리는 중이에요\./, /보호자 답을 기다리는 중/, '/teacher/consults/r1'],
    [req('r2', '하늘', 'director_review'), /하늘 상담은 원장님이 확인하는 중이에요\./, /원장님이 확인하는 중/, '/teacher/consults/r2'],
    [req('r3', '새봄', 'on_hold', { hold_until: '2027-01-05' }), /새봄 상담은 1월 5일까지 보류해 두었어요\./, /1월 5일까지 보류/, '/teacher/consults/r3'],
    [req('r4', '노을', 'assigning'), /노을 상담은 담당 선생님을 정하는 중이에요\./, /담당 선생님을 정하는 중/, '/teacher/consults/r4'],
    [req('r5', '다온', 'preparing_slots'), /다온 상담은 시간 후보를 고르는 중이에요\./, /시간 후보를 고르는 중/, '/teacher/consults/r5'],
    [req('r6', '마루', 'other_teacher', { waiting_card_id: 'card-6' }), /마루 상담은 다른 선생님이 확인하는 중이에요\./, /다른 선생님이 확인하는 중/, '/teacher/inbox/card-6'],
  ];
  for (const [item, sayRe, lineRe, href] of cases) {
    const html = show({ consults: [item] });
    assert.match(html, sayRe);
    assert.match(html, lineRe);
    assert.ok(html.includes(`href="${href}"`), `expected link ${href}`);
  }
});

test('[TEST] 지금 확인할 상담과 기다리는 중인 상담은 서로 섞지 않고 따로 보여 줘요', () => {
  const todo = { id: 'card-todo', request_id: 'req-todo', kind: 'consult_slots', child_name: '하늘', request_type: 'consultation', title: '상담' };
  const html = show({
    cards: [todo],
    consults: [
      { id: 'req-todo', type: 'consultation', title: '하늘 상담', status: 'awaiting_review', status_label: '확인 필요', child_name: '하늘' },
      req('req-gaon', '가온', 'choosing_slots'),
    ],
  });
  const todoSection = html.match(/<section[^>]*aria-label="상담"[\s\S]*?<\/section>/)?.[0] ?? '';
  const waitSection = html.match(/<section[^>]*aria-label="기다리는 중인 상담"[\s\S]*?<\/section>/)?.[0] ?? '';
  assert.ok(todoSection, 'actionable section missing');
  assert.ok(waitSection, 'waiting section missing');
  assert.match(todoSection, /href="\/teacher\/inbox\/card-todo".*하늘 상담.*보호자가 고른 시간을 확정해 주세요/);
  assert.doesNotMatch(todoSection, /가온/);
  assert.match(waitSection, /href="\/teacher\/consults\/req-gaon".*가온 상담.*보호자가 시간을 고르는 중/);
  assert.doesNotMatch(waitSection, /하늘/);
});

test('[TEST] 원장 보고 카드나 원장 확인 중인 상담은 지금 확인할 것에 넣지 않아요', () => {
  const report = { id: 'card-rep', request_id: 'req-esc', kind: 'director_report', child_name: '하늘', request_type: 'consultation', title: '긴급 상담' };
  const escSlots = { id: 'card-slots', request_id: 'req-esc', kind: 'consult_slots', child_name: '하늘', request_type: 'consultation', title: '긴급 상담' };
  const html = show({
    cards: [report, escSlots],
    consults: [req('req-esc', '하늘', 'director_review')],
  });
  assert.doesNotMatch(html, /aria-label="상담"/);
  assert.doesNotMatch(html, /확정해 주세요/);
  assert.match(html, /지금 확인할 상담 요청은 없어요\. 하늘 상담은 원장님이 확인하는 중이에요\./);
  assert.match(html, /aria-label="기다리는 중인 상담".*href="\/teacher\/consults\/req-esc"/);
});

test('[TEST] 기다리는 상담이 여럿이면 최대 3건까지 열고 더 있으면 상담에서 더 보기로 이어져요', () => {
  const four = ['가온', '나래', '다온', '라온'].map((name, i) => req(`r-${i}`, name, 'choosing_slots'));
  const html = show({ consults: four });
  assert.match(html, /지금 확인할 상담 요청은 없어요\. 보호자가 시간을 고르는 중인 상담이 4건 있어요\./);
  assert.equal((html.match(/href="\/teacher\/consults\/r-\d+"/g) ?? []).length, 3);
  assert.match(html, /href="\/teacher\/consults"[^>]*>상담에서 더 보기/);
});

test('[TEST] 확인할 상담도 기다리는 상담도 정말 없으면 지금처럼 없다고 해요', () => {
  const booked = { id: 'req-booked', type: 'consultation', title: '확정 상담', status: 'sent_or_booked', status_label: '예약됨', child_name: '하늘' };
  const html = show({ consults: [booked] });
  assert.match(html, /지금 확인할 상담 요청은 없어요\./);
  assert.doesNotMatch(html, /기다리는 중|고르는 중|aria-label="기다리는 중인 상담"/);
  assert.match(html, /href="\/teacher\/consults"[^>]*>상담 열기/);
});

test('[TEST] 판단 필요(uncertain) 상담에서 보호자가 시간을 고르면 할 일로 보여 주고, 고르는 중이면 기다리는 중으로만 보여 줘요', async () => {
  const calls = [];
  const uncertainCard = { id: 'card-unc', request_id: 'req-unc', kind: 'consult_slots', child_name: '가온', request_type: 'consultation', title: '판단 필요 상담' };
  const reportCard = { id: 'card-unc-rep', request_id: 'req-unc', kind: 'director_report', child_name: '가온', request_type: 'consultation', title: '판단 필요 보고' };
  const { default: AskCapture } = await fixture(`export { default } from '@/v2/live/AskV2';`, {
    '@tanstack/react-query': `export const useQuery = (opts) => {
      globalThis.__captured.set(opts.queryKey[0], opts);
      return {
        data: !opts.enabled ? undefined : opts.queryKey[0] === "ask-cards" ? globalThis.__cards : opts.queryKey[0] === "ask-consult-requests" ? globalThis.__consults : undefined,
        isFetching: false, isError: false, isSuccess: true,
      };
    };`,
    '@/api/client': `export const api = async (url) => {
      globalThis.__urls.push(url);
      if (url.includes("filter=needs_review")) return { items: [], total: 0 };
      if (url.includes("filter=uncertain")) return { items: globalThis.__uncertain, total: globalThis.__uncertain.length };
      return { items: [], total: 0 };
    };`,
    '@/api/reviews': 'export const useFollowups = () => ({ mixed: [], cardOf: () => undefined, loading: false });',
    '@/api/staff': 'export const useStaffAsk = () => ({});',
    '@/app/session': 'export const useSession = () => ({ user: { id: "t" } });',
    '@/v2/live/ActionCards': 'export const ActionCards = () => null;',
    '@/v2/live/AskV2.css': '',
    '@/v2/live/Icons': 'export const Chev = () => null; export const Send = Chev;',
    '@/v2/live/OnState': 'export const Facts = () => null;',
    '@/v2/live/media': 'export const useClassId = () => "c"; export const useKids = () => ({}); export const thisWeek = () => ({ today: "2026-12-30" }); export const EvidenceChips = () => null;',
  });
  globalThis.__captured = new Map();
  globalThis.__urls = calls;
  globalThis.__uncertain = [uncertainCard, reportCard];
  globalThis.__cards = [];
  globalThis.__consults = [];
  globalThis.window = globalThis;
  globalThis.sessionStorage = {
    getItem: (k) => (k.endsWith('.at') ? null : JSON.stringify([{ id: 1, q: '지금 확인할 상담 요청 보여줘', tasks: ['consult'] }])),
  };
  renderToStaticMarkup(createElement(MemoryRouter, null, createElement(AskCapture)));
  const fetchedCards = await globalThis.__captured.get('ask-cards').queryFn();
  assert.ok(fetchedCards.some((c) => c.id === 'card-unc'), `ask-cards should include uncertain card, saw urls: ${calls.join(', ')}`);

  // 보호자가 시간을 고른 뒤(awaiting_review): 할 일로 보여야 하고 director_report는 빠진다.
  globalThis.__cards = fetchedCards;
  globalThis.__consults = [];
  const todoHtml = renderToStaticMarkup(createElement(MemoryRouter, null, createElement(AskCapture)));
  const todoSection = todoHtml.match(/<section[^>]*aria-label="상담"[\s\S]*?<\/section>/)?.[0] ?? '';
  assert.ok(todoSection, 'expected actionable section for uncertain consultation');
  assert.match(todoSection, /href="\/teacher\/inbox\/card-unc".*보호자가 고른 시간을 확정해 주세요/);
  assert.doesNotMatch(todoSection, /card-unc-rep/);

  // 보호자가 아직 고르는 중(needs_info): 할 일에 섞이지 않고 기다리는 중인 상담에만 나온다.
  globalThis.__consults = [req('req-unc', '가온', 'choosing_slots')];
  const waitHtml = renderToStaticMarkup(createElement(MemoryRouter, null, createElement(AskCapture)));
  assert.doesNotMatch(waitHtml, /aria-label="상담"/);
  assert.match(waitHtml, /aria-label="기다리는 중인 상담".*href="\/teacher\/consults\/req-unc"/);
});

test('[TEST] AskV2의 상담 카드와 상담 요청 조회는 창 포커스·재연결 시 자동 재조회를 끈다', async () => {
  const { default: AskOpts } = await fixture(`export { default } from '@/v2/live/AskV2';`, {
    '@tanstack/react-query': `export const useQuery = (opts) => {
      globalThis.__opts.set(opts.queryKey[0], opts);
      return { data: undefined, isFetching: false, isError: false, isSuccess: true };
    };`,
    '@/api/client': 'export const api = () => new Promise(() => {});',
    '@/api/reviews': 'export const useFollowups = () => ({ mixed: [], cardOf: () => undefined, loading: false });',
    '@/api/staff': 'export const useStaffAsk = () => ({});',
    '@/app/session': 'export const useSession = () => ({ user: { id: "t" } });',
    '@/v2/live/ActionCards': 'export const ActionCards = () => null;',
    '@/v2/live/AskV2.css': '',
    '@/v2/live/Icons': 'export const Chev = () => null; export const Send = Chev;',
    '@/v2/live/OnState': 'export const Facts = () => null;',
    '@/v2/live/media': 'export const useClassId = () => "c"; export const useKids = () => ({}); export const thisWeek = () => ({ today: "2026-12-30" }); export const EvidenceChips = () => null;',
  });
  globalThis.__opts = new Map();
  globalThis.window = globalThis;
  globalThis.sessionStorage = {
    getItem: (k) => (k.endsWith('.at') ? null : JSON.stringify([{ id: 1, q: '상담 요청 확인해 줘', tasks: ['consult'] }])),
  };
  renderToStaticMarkup(createElement(MemoryRouter, null, createElement(AskOpts)));
  for (const key of ['ask-cards', 'ask-consult-requests']) {
    const opts = globalThis.__opts.get(key);
    assert.equal(opts.refetchOnWindowFocus, false, `${key} refetchOnWindowFocus`);
    assert.equal(opts.refetchOnReconnect, false, `${key} refetchOnReconnect`);
  }
});

test('[TEST] loadConsultRequests는 waiting_only=true로 조회하고 페이지 경계 중복 요청 ID를 제거한다', async () => {
  const { loadConsultRequests } = await fixture(`export { loadConsultRequests } from '@/v2/live/askConsult';`, {
    '@/api/client': `export const api = async (url) => {
      globalThis.__reqUrls.push(url);
      if (url.includes("page=1")) return { items: [globalThis.__r1, globalThis.__r2], total: 3 };
      if (url.includes("page=2")) return { items: [globalThis.__r2, globalThis.__r3], total: 3 };
      return { items: [], total: 3 };
    };`,
  });
  globalThis.__reqUrls = [];
  globalThis.__r1 = req('r1', '가온', 'choosing_slots');
  globalThis.__r2 = req('r2', '하늘', 'waiting_parent');
  globalThis.__r3 = req('r3', '다온', 'on_hold');
  const rows = await loadConsultRequests();
  assert.ok(globalThis.__reqUrls.every((u) => u.includes('waiting_only=true')), `expected waiting_only=true in ${globalThis.__reqUrls.join(', ')}`);
  assert.deepEqual(rows.map((r) => r.id), ['r1', 'r2', 'r3']);
});
