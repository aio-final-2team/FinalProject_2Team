import assert from 'node:assert/strict';
import test from 'node:test';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router';
import { fixture } from './render.mjs';

const mocks = {
  '@/api/client': 'export class ApiError extends Error {}; export const api = () => new Promise(() => {});',
  '@/api/requests': 'export const useAiAnswered = () => ({ data: [] }); export const useRequest = () => ({ }); export const slotLabel = () => ""; export const TYPE_LABEL = {};',
  '@/api/staff': 'export const useStaffAsk = () => ({});',
  '@/api/reviews': 'export const useFollowups = () => ({ mixed: [], cardOf: () => undefined, loading: false }); export const useMyConsultation = () => ({ data: null }); export const useReviewList = () => ({ data: [] });',
  '@/app/session': 'export const useSession = () => ({ user: { id: "t" } });',
  '@/components/Toast': 'export const useToast = () => () => {};',
  '@/components/useSheetBack': 'export const useSheetBack = () => {};',
  '@/v2/live/ActionCards': 'export const ActionCards = () => null;',
  '@/v2/live/AskV2.css': '',
  '@/v2/live/Icons': 'export const Chev = () => null; export const Send = Chev;',
  '@/v2/live/OnState': 'export const Fail = () => null; export const LoadFailLine = Fail; export const Facts = Fail;',
  '@/v2/live/media': 'export const useClassId = () => "c"; export const useKids = () => ({}); export const thisWeek = () => ({ today: "2026-12-23" }); export const EditField = () => null; export const EvidenceChips = EditField;',
};
const { default: AskV2, answerTurn } = await fixture(`export { default, answerTurn } from '@/v2/live/AskV2';`, mocks);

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

test('[TEST] W-6 카드와 본문, 실행 확인을 각각 보존한다', () => {
  const mixed = answerTurn({answer: '위 상담 준비에서 확인해요', task_keys: ['consult'], display_answer: '함께 볼 내용', actions: [{kind:'record_add'}]});
  assert.deepEqual(mixed.tasks, ['consult']);
  assert.equal(mixed.a, '함께 볼 내용');
  assert.equal(mixed.actions[0].kind, 'record_add');
  const quoted = "위의 '남은 업무' 버튼에서 바로 볼 수 있어요.";
  assert.equal(answerTurn({answer:quoted}).a, quoted);
  assert.equal(answerTurn({answer:quoted}).tasks, undefined);
  assert.equal(answerTurn({answer:quoted,task_keys:['left'],display_answer:''}).a, '');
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

test('[TEST] W-7 문구와 무관하게 허용된 케어 이동만 보여 준다', () => {
  assert.equal(answerTurn({answer:'오늘 돌봄 목록을 열어 보세요', show_care_link:true}).showCare, true);
  assert.equal(answerTurn({answer:'‘오늘 케어’ 화면은 누가 봐요?'}).showCare, false);
});
