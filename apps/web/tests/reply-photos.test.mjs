import assert from 'node:assert/strict';
import { afterEach, beforeEach, test } from 'node:test';
import { fixture } from './render.mjs';

// 화면 상태와 서버 응답만 직접 주고, 고르는 조건·받는 집 계산·보내기는 실제 코드를 써요.
const { draw } = await fixture(`import ReplyPhotos from '@/v2/live/ReplyPhotos'; import ThreadV2 from '@/v2/live/ThreadV2';
  import {renderToStaticMarkup} from 'react-dom/server'; import {MemoryRouter, Route, Routes} from 'react-router';
  export function draw(props) { let tree; const once = (node) => renderToStaticMarkup(<MemoryRouter initialEntries={[globalThis.reply.at]}><Routes><Route path="/:cardId" element={node}/></Routes></MemoryRouter>);
    const Capture = () => { globalThis.reply.i = 0; tree = props ? ReplyPhotos(props) : ThreadV2(); return null; }; once(<Capture/>);
    return { tree, html: props ? once(tree) : '' }; }`, {
  react: `export * from 'react'; export const useState = (first) => { const s = globalThis.reply, i = s.i++;
    if (!(i in s.state)) s.state[i] = typeof first === 'function' ? first() : first; return [s.state[i], (v) => { s.state[i] = typeof v === 'function' ? v(s.state[i]) : v; }]; }; export const useEffect = (run) => { run(); };`,
  '@tanstack/react-query': `export const useQueries = ({queries}) => queries.map((q) => ({ data: globalThis.reply.days[q.queryKey[2]] ?? {items:[],children:[],review:[]}, ...globalThis.reply.late?.[q.queryKey[2]] }));
    export const useQuery = () => ({ data: globalThis.reply.card }), useMutation = () => ({}), useQueryClient = () => ({ invalidateQueries: async () => {} });`,
  '@/api/reviews': 'export const useCardsOf = () => ({}), useFollowups = () => ({byCard:new Map()}), useMyConsultation = useCardsOf, useReviewList = useCardsOf, useStaffReviews = () => ({decide:{}});',
  '@/app/session': `export const useSession = () => ({ user: { id: 'teacher' } });`,
  '@/components/Icon': 'export const Icon = () => null;', '@/api/feed': 'export const useCreatePost = () => ({}), usePhotoUrl = useCreatePost;',
  '@/components/Brand': 'export const SymbolMark = () => null, Buddy = SymbolMark, BuddyMotion = SymbolMark, Wordmark = SymbolMark, MainLogo = SymbolMark;', '@/components/Toast': 'export const useToast = () => () => {};',
  '@/features/reviews/ReviewsPage': `export const reasonText = () => '';`, '@/v2/live/ReviewsV2': 'export const ACTION = {}, STAYS = "";',
  '@/v2/live/media': `export const EvidenceChips = () => null, KidGrid = EvidenceChips, dayLong = (d) => d, thisWeek = () => ({today:'2026-12-28'}), useClassId = () => 'star',
    useKids = () => ({ data: [['a','하람'],['b','로아'],['c','다온']].map(([id,display_name]) => ({id,display_name})) });`,
  '@/v2/live/ThreadActions': `export const Sheet = ({children}) => <div>{children}</div>, MoreMenu = () => null, ReasonSheet = MoreMenu, dayText = () => '', submitAction = dayText;`,
  '@/v2/live/NotesFlowV2': 'export const useTodayNotes = () => ({});', '@/v2/live/PhotoViewer': 'export default () => null;', '@/v2/live/RecordSheet': 'export default () => null;',
});
const photo = (id, kids, status = 'ready', extra = []) => ({ id, status, file_url: '', faces: [...kids.map((k) => ({ id: `${id}-${k}`, child_id: k, box: [] })), ...extra] });
const day = (...items) => ({ items, review: [], children: ['a', 'b', 'c'].map((k) => ({ child_id: k, photo_ids: items.filter((p) => p.faces.some((f) => f.child_id === k)).map((p) => p.id) })) });
const nodes = (n) => !n || typeof n !== 'object' ? [] : Array.isArray(n) ? n.flatMap(nodes) : [n, ...nodes(n.props?.children)];
const show = () => { const { tree, html } = draw({ cls: 'star', child: 'a', childName: '하람', onSent: (n) => { reply.done = n; } }); const all = nodes(tree);
  return { html, thumbs: all.filter((n) => n.props.p), pick: (id) => all.find((n) => n.props.p?.id === id).props.onClick(), send: () => all.find((n) => n.props.className === 'b1').props.onClick() }; };
const inquiry = () => ({ card: { kind: 'reply_draft', status: 'pending', is_closed: false, draft: { text: '초안' }, check_result: { passed: true } }, messages: [], evidence: [], timeline: [],
  request: { type: 'inquiry', status: 'awaiting_review', child_id: 'a', classroom_id: 'star', child_name: '하람' } });
const thread = () => nodes(draw().tree), find = (text) => thread().find((n) => n.props.children === text), box = () => thread().find((n) => n.type === 'textarea').props;
const { fetch } = globalThis;
beforeEach(() => { globalThis.reply = { at: '/one', card: inquiry(), state: [], sent: [], answer: () => Response.json({}), days: {
  '2026-12-28': day(photo('solo', ['a']), photo('group', ['a', 'b', 'c']), photo('other', ['b']), photo('unknown', ['a'], 'ready', [{ id: 'x', child_id: null, box: [] }]), photo('blur', ['a'], 'blurry'), photo('album', ['a'], 'published')),
  '2026-12-26': day(photo('old', ['a']), photo('older', ['a'])) } };
  globalThis.fetch = async (url, { body }) => { reply.sent.push([url, JSON.parse(body).photo_ids]); return reply.answer(); }; });
afterEach(() => { globalThis.fetch = fetch; delete globalThis.reply; });

test('[TEST] 이 아이 얼굴이 붙은 안 보낸 사진만 고르고, 나머지는 까닭을 보여요', () => {
  const { thumbs, html } = show();
  assert.deepEqual(thumbs.map((t) => [t.props.p.id, !!t.props.onClick, t.props.tag]), [['solo', true, '하람'], ['group', true, '하람 외 2'],
    ['unknown', false, '얼굴 확인'], ['blur', false, '흐림'], ['album', false, '앨범에 있어요']]);
  assert.match(html, /얼굴 확인이 남은 사진은 사진 화면에서 먼저 정리해 주세요.*href="\/teacher\/photos"/);
});

test('[TEST] 오늘 사진이 한 장이라도 있으면 오늘만, 하나도 없을 때만 지난 날을 보여요', () => {
  const ids = () => show().thumbs.map((t) => t.props.p.id);
  reply.late = { '2026-12-26': { data: undefined, isLoading: true } };
  assert.ok(!ids().includes('old')); /* 지난 날을 아직 못 읽었어도 오늘 사진은 바로 보인다 */
  reply.days['2026-12-28'] = day(photo('album', ['a'], 'published'));
  assert.deepEqual(ids(), ['album']);
  reply.days['2026-12-28'] = day(photo('other', ['b']));
  assert.match(show().html, /사진을 불러오고 있어요/);
  delete reply.late;
  assert.deepEqual(ids(), ['old', 'older']);
  assert.match(show().html, /aria-label="2026-12-26"/);
});

test('[TEST] 사진이 하나도 없으면 글로만 보내도 된다고 하고 사진 화면으로 보내지 않아요', () => {
  reply.days = { '2026-12-28': day(photo('other', ['b'])) };
  assert.match(show().html, /이 아이 얼굴이 붙은 최근 사진이 없어요\. 답장은 글로만 보내도 돼요\./);
  assert.doesNotMatch(show().html, /href=/);
});

test('[TEST] 누르기 전에 받는 집을 보이고, 고른 사진이 바뀌면 따라 바뀌어요', () => {
  show().pick('solo'); show().pick('group');
  assert.match(show().html, /하람이네 말고 2집도 받아요\(로아·다온\).*2장 앨범에 보내기/);
  show().pick('group');
  assert.match(show().html, /하람이네만 받아요.*1장 앨범에 보내기/);
});

test('[TEST] 고른 사진만 찍은 날짜별로 보내고, 서버가 막으면 까닭을 알려요', async () => {
  reply.days['2026-12-28'] = day(photo('other', ['b'])); reply.days['2026-12-27'] = day(photo('group', ['a', 'b', 'c']));
  show().pick('group'); show().pick('old');
  await show().send();
  const to = '/api/v1/classrooms/star/class-photos/publish?taken_on=';
  assert.deepEqual([reply.sent, reply.done], [[[`${to}2026-12-27`, ['group']], [`${to}2026-12-26`, ['old']]], 2]);
  reply.answer = () => Response.json({ error: { details: { faces: [{ photo_id: 'group', face_id: 'group-a' }] } } }, { status: 409 });
  await show().send();
  assert.match(show().html, /얼굴 확인이 남은 사진 1장은 뺐어요/);
});

test('[TEST] 답장 칸에서만 붙이고, 보낸 뒤에도 쓰던 답장은 그대로예요', () => {
  box().onChange({ target: { value: '고친 답장', style: {} } });
  find('사진 골라 앨범에 보내기').props.onClick();
  thread().find((n) => n.props.onSent).props.onSent(2);
  assert.equal(thread().find((n) => n.props.role === 'status').props.children.join(''), '사진 2장을 앨범에 보냈어요. 답장은 아직 보내지 않았어요');
  assert.equal(box().value, '고친 답장');
  reply.card.card.status = reply.card.request.status = 'on_hold';
  assert.equal(find('사진 골라 앨범에 보내기'), undefined);
  reply.card.card.status = reply.card.request.status = 'sent';
  reply.card.card.is_closed = true;
  assert.ok(!thread().some((n) => n.props.role === 'status')); /* 답장이 나간 글에 '아직 보내지 않았어요'가 남지 않는다 */
});

test('[TEST] 고쳐 쓰다 사진 화면이나 다른 글에 다녀와도 그 글에만 고친 답장이 남아요', () => {
  globalThis.localStorage = new (class { getItem(k) { return this[k] ?? null; } setItem(k, v) { this[k] = v; } removeItem(k) { delete this[k]; } })();
  const open = (at) => { Object.assign(reply, { at, state: [] }); return box().value; };
  const visit = () => { box().onChange({ target: { value: '고친 답장', style: {} } }); find('사진 골라 앨범에 보내기').props.onClick(); };
  visit();
  assert.deepEqual([open('/one'), !!find('AI 초안 · 고침')], ['고친 답장', true]);
  find('처음 초안으로').props.onClick();
  assert.deepEqual([box().value, open('/one')], ['초안', '초안']);
  visit();
  assert.deepEqual([open('/two'), open('/one')], ['초안', '고친 답장']); /* 다른 글에는 안 나오고, 돌아오면 그대로다 */
  delete globalThis.localStorage;
});
