import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

// 접힌 줄(useState(false))은 globalThis.open일 때만 펼쳐 그려요.
const { render } = await fixture(`
  import { Preparation } from '@/v2/live/Preparation';
  import { renderToStaticMarkup } from 'react-dom/server';
  export const render = (card) => renderToStaticMarkup(<Preparation sourceId="s" card={card} />);
`, {
  react: 'export const useState = v => [v === false ? !!globalThis.open : v, () => {}]; export const useRef = () => ({}); export const useEffect = () => {};',
  '@/api/client': 'export class ApiError extends Error { constructor(status) { super(""); this.status = status; } }',
  '@/api/reviews': `import { ApiError } from '@/api/client';
    export const usePreparation = (id, find) => find && globalThis.finding ? { isPending: true } : globalThis.status ? { isError: true, error: new ApiError(globalThis.status) }
      : globalThis.memo ? { data: globalThis.memo } : { isPending: true };`,
  '@/v2/live/OnState': 'export const LoadFailLine = ({text}) => <p>{text}</p>;',
});
const notes = [['2026-09-02', '줄에 두 번 걸렸어요.'], ['2026-10-14', '한 번 넘었어요.'], ['2026-12-08', '열두 번 넘었어요.'], ['2026-12-09', '그림을 그렸어요.']]
  .map(([date, text]) => ({ date, text }));
const changes = [{ text: '걸리다가 열두 번까지 넘어요.', dates: ['2026-09-02', '2026-12-08'] }];
const draw = (memo, { open = false, status = 0, card = false } = {}) => { Object.assign(globalThis, { memo, open, status }); return render(card); };

test('[TEST] 달라진 것이 맨 위에 오고, 지난 알림장은 달별로 접혀 있어요', () => {
  const html = draw({ notes, changes });
  assert.ok(html.indexOf('그동안 달라진 것') < html.indexOf('지난 알림장'));
  assert.match(html, /9월 2일 ~ 12월 8일 · 알림장 2개/);
  assert.ok(html.indexOf('12월</span>') < html.indexOf('10월</span>') && html.indexOf('10월</span>') < html.indexOf('9월</span>'));
  for (const note of notes) assert.doesNotMatch(html, new RegExp(note.text));
});
test('[TEST] 누르면 근거가 된 날의 원문만 보여요', () => {
  const [found] = draw({ notes, changes }, { open: true }).split('aria-label="지난 알림장"');
  assert.match(found, /9월 2일 \(수\)<\/p><p[^>]*>줄에 두 번 걸렸어요\./);
  assert.match(found, /열두 번 넘었어요\./);
  assert.doesNotMatch(found, /한 번 넘었어요|그림을 그렸어요/);
});
test('[TEST] AI가 답하지 못하면 지난 알림장만, 뚜렷한 변화가 없으면 없다고 보여요', () => {
  const failed = draw({ notes, changes: null });
  assert.doesNotMatch(failed, /그동안 달라진 것/);
  assert.match(failed, /지난 알림장/);
  assert.match(draw({ notes, changes: [] }), /지난 알림장에서 뚜렷한 변화는 찾지 못했어요/);
});
test('[TEST] 준비가 없는 상담에는 빈 카드도 그리지 않아요', () => {
  assert.equal(draw(null, { status: 404, card: true }), '');
  assert.equal(draw({ notes: [], changes: [] }, { card: true }), '');
  assert.equal(draw({}, { card: true }), '');
  assert.match(draw(null, { status: 500, card: true }), /지난 알림장을 불러오지 못했어요/);
  assert.match(draw(null), /불러오고 있어요/);
});
test('[TEST] AI가 읽는 동안에도 지난 알림장은 먼저 보여요', () => {
  globalThis.finding = true;
  const html = draw({ notes, changes: null });
  globalThis.finding = false;
  assert.match(html, /달라진 것을 찾고 있어요[\s\S]*지난 알림장[\s\S]*12월/);
});
