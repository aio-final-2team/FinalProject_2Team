import assert from 'node:assert/strict';
import test from 'node:test';
import { fixture } from './render.mjs';

const { render, threads, toWhom } = await fixture(`
  import { Comments } from '@/features/feed/Comments';
  import { renderToStaticMarkup } from 'react-dom/server';
  export { threads, toWhom } from '@/features/feed/Comments';
  export const render = (draft = { text: '' }) => renderToStaticMarkup(<Comments postId="p" draft={draft} setDraft={() => {}} onChange={() => {}} />);
`, {
  '@tanstack/react-query': `export const useQueryClient = () => ({}), useMutation = () => ({}), useQuery = () => ({ data: globalThis.items });`,
  '@/api/client': 'export class ApiError extends Error {} export const api = () => {};',
  '@/features/feed/parts': 'export const ago = () => "3시간 전";',
});
const c = (id, more = {}) => ({ id, body: `[TEST] ${id}`, author_label: '지아 보호자', created_at: '2026-12-30T00:00:00Z', can_delete: false,
  parent_id: null, reply_to_label: null, like_count: 0, liked_by_me: false, deleted: false, ...more });
const show = (items, draft) => { globalThis.items = items; try { return render(draft); } finally { delete globalThis.items; } };
const replies = (n) => Array.from({ length: n }, (_, i) => c(`r${i}`, { parent_id: 'a' }));

test('[TEST] 답글은 서버 순서대로 제 원댓글 밑에 묶인다', () => {
  const got = threads([c('a'), ...replies(2), c('b')]);
  assert.deepEqual(got.map((t) => [t.root.id, t.replies.map((r) => r.id)]), [['a', ['r0', 'r1']], ['b', []]]);
});

test('[TEST] 답글 둘까지는 펼치고 셋부터는 접는다', () => {
  const two = show([c('a'), ...replies(2)]);
  assert.match(two, /r1/); assert.doesNotMatch(two, /개 보기/);
  const five = show([c('a'), ...replies(5)]);
  assert.match(five, /답글 5개 보기/); assert.doesNotMatch(five, /r0/);
});

test('[TEST] 지운 자리에는 말만 남고 이름·하트·답글 단추가 없다', () => {
  const html = show([c('a', { deleted: true, body: '지운 댓글이에요', author_label: '' }), ...replies(1)]);
  assert.match(html, /지운 댓글이에요/);
  assert.equal(html.match(/답글 달기/g).length, 1); assert.equal(html.match(/aria-pressed/g).length, 1);
});

test('[TEST] 누구에게 쓰는 답글인지 입력칸 위에 보인다', () => {
  assert.match(show([c('a')], { text: '', to: { id: 'a', who: '지아 보호자' } }), /지아 보호자님에게 답글/);
  assert.equal(toWhom('별빛반 선생님'), '별빛반 선생님에게'); assert.equal(toWhom('나'), '내 댓글에');
  assert.match(show([c('a'), c('r', { parent_id: 'a', reply_to_label: '가온 보호자' })]), /cmt-at">가온 보호자/);
});
