import assert from 'node:assert/strict';
import test from 'node:test';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { fixture } from './render.mjs';

const mocks = {
  '@/api/client': 'export class ApiError extends Error {}; export const api = () => new Promise(() => {});',
  '@/api/staff': 'export const useStaffAsk = () => ({});',
  '@/api/reviews': 'export const useFollowups = () => ({ mixed: [], cardOf: () => undefined, loading: false });',
  '@/app/session': 'export const useSession = () => ({ user: { id: "t" } });',
  '@/components/useSheetBack': 'export const useSheetBack = () => {};',
  '@/v2/live/ActionCards': 'export const ActionCards = () => null;',
  '@/v2/live/AskV2.css': '',
  '@/v2/live/Icons': 'export const Chev = () => null; export const Send = Chev;',
  '@/v2/live/OnState': 'export const Fail = () => null; export const LoadFailLine = Fail; export const Facts = Fail;',
  '@/v2/live/media': 'export const useClassId = () => "c"; export const useKids = () => ({}); export const thisWeek = () => ({ today: "2026-12-23" }); export const EditField = () => null; export const EvidenceChips = EditField;',
};
const { default: AskV2, cardsIn, noteBefore } = await fixture(`export { default, cardsIn, noteBefore } from '@/v2/live/AskV2';`, mocks);

test('[TEST] W-22 입력한 업무 질문은 예시와 같아도 서버로 보낸다', async () => {
  const { default: Form } = await fixture(`export { default } from '@/v2/live/AskV2';`, {
    ...mocks,
    react: `export const useRef = current => ({ current }), useEffect = () => {},
      useState = v => [typeof v === 'function' ? [] : v === '' ? globalThis.question : v, () => {}];`,
    '@/api/staff': `export const useStaffAsk = () => ({ mutateAsync: q => globalThis.sent.push(q) });`,
  });
  globalThis.sent = [];
  for (const q of ['상담 요청 확인해 줘', '남은 업무']) {
    globalThis.question = q;
    Form().props.children.find(x => x.type === 'form').props.onSubmit({preventDefault() {}});
  }
  assert.deepEqual(globalThis.sent, ['상담 요청 확인해 줘', '남은 업무']);
  delete globalThis.sent;
  delete globalThis.question;
});

test('서버의 정해진 문장만 카드로 바꾸고 다른 답은 글로 둬요', () => {
  assert.deepEqual(cardsIn("위의 '남은 업무' 버튼에서 바로 볼 수 있어요."), ['left']);
  assert.deepEqual(cardsIn("위의 '오늘 일정', '상담 준비' 버튼에서 바로 볼 수 있어요."), ['today', 'consult']);
  for (const text of ['', '위의  버튼에서 바로 볼 수 있어요.', "준비물은 위의 '남은 업무' 버튼에서 바로 볼 수 있어요."])
    assert.deepEqual(cardsIn(text), []);
});

test('투약·귀가 건수가 앞줄에 붙어 와도 카드를 열고 건수는 글로 남겨요', () => {
  const answer = "아직 안 끝난 투약 2건도 있어요. ‘오늘 케어’ 화면에서 확인해 주세요.\n위의 '남은 업무' 버튼에서 바로 볼 수 있어요.";
  assert.deepEqual(cardsIn(answer), ['left']);
  assert.equal(noteBefore(answer), '아직 안 끝난 투약 2건도 있어요. ‘오늘 케어’ 화면에서 확인해 주세요.');
  assert.equal(noteBefore("위의 '남은 업무' 버튼에서 바로 볼 수 있어요."), '');
});

test('되묻기가 저장된 옛 대화는 다시 시도할 수 있게 열고, 카드는 그대로 열어요', () => {
  globalThis.window = globalThis;
  globalThis.sessionStorage = { getItem: () => JSON.stringify([{ id: 1, q: '내일 준비물 있나요?', clarify: true }, { id: 2, q: '남은 업무', tasks: ['left'] }]) };
  const html = renderToStaticMarkup(createElement(QueryClientProvider, { client: new QueryClient() }, createElement(MemoryRouter, null, createElement(AskV2))));
  assert.equal(html.match(/>다시 시도</g).length, 1);
  /* 저장된 '남은 업무'도 할 일 목록 대신 받은함으로 보낸다 */
  assert.match(html, /href="\/teacher\/inbox"[^>]*>받은함 열기/);
  assert.doesNotMatch(html, /확인할 글 \d+건|받은 글 같이 확인해 줘|role="dialog"/);
});
