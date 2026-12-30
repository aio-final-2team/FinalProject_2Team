import assert from 'node:assert/strict';
import { afterEach, beforeEach, test } from 'node:test';
import { fixture } from './render.mjs';

// 화면 상태와 서버 응답만 직접 주고, 무엇을 언제 지우고 남기는지는 실제 코드를 써요.
const { draw, ApiError, LoginPage, InvitesPage, NotesFlowV2 } = await fixture(`export { ApiError } from '@/api/client'; export { default as NotesFlowV2 } from '@/v2/live/NotesFlowV2'; export { InvitesPage } from '@/features/account/InvitesPage'; export { LoginPage } from '@/features/login/LoginPage';
  import {renderToStaticMarkup} from 'react-dom/server'; import {MemoryRouter} from 'react-router';
  export function draw(view, props = {}) { let tree; const Capture = () => { const s = globalThis.kept; s.i = 0; s.state = s.states[view.name] ??= []; tree = view(props); return null; };
    renderToStaticMarkup(<MemoryRouter initialEntries={[globalThis.kept.at]}><Capture/></MemoryRouter>); return tree; }`, {
  react: `export * from 'react'; export const useState = (first) => { const s = globalThis.kept, i = s.i++, state = s.state;
    if (!(i in state)) state[i] = typeof first === 'function' ? first() : first; return [state[i], (v) => { state[i] = typeof v === 'function' ? v(state[i]) : v; }]; };
    export const useEffect = (run) => { run(); }; export const useMemo = (make) => make(); export const useRef = (current) => ({ current });`,
  '@tanstack/react-query': `export const useQuery = ({ queryKey }) => globalThis.kept.query(queryKey) ?? { data: undefined, refetch() {} };
    export const useMutation = () => ({ mutate() {} }), useQueryClient = () => ({ setQueryData() {}, invalidateQueries: async () => {} });`,
  '@/app/session': `export const useSession = () => ({ role: globalThis.kept.role, user: { id: 'teacher' }, signIn: async (...x) => { globalThis.kept.sent.push(x); return { role: 'teacher' }; } });
    export const DEMO_ACCOUNTS = {}, DEMO_PASSWORD = '', HOME = {}, SPLASH_KEY = 'splash';`,
  '@/api/account': `export const RELATION_LABEL = {}, digits = (v) => v.replace(/\\D/g, ''), showPhone = (v) => v, useInvites = () => ({ data: [] }), useRevokeInvite = () => ({});
    export const useCreateInvite = () => ({ mutate: (body, { onSuccess }) => onSuccess({ dev_code: '123456', invite: { phone: body.phone } }) });`,
  '@/features/account/classrooms': 'export const useKnownClassrooms = () => ({ classes: [] }), useAllChildren = () => ({ children: [] });',
  '@/components/Icon': 'export const Icon = () => null;', '@/components/Toast': 'export const useToast = () => () => {};', '@/features/account/kakao': 'export const startKakao = () => {};', '@/assets/brand/yuchion-logo-motion.js': 'export const mountLogoMotion = () => () => {};',
  '@/components/Brand': 'export const SymbolMark = () => null, Buddy = SymbolMark, BuddyMotion = SymbolMark, Wordmark = SymbolMark, MainLogo = SymbolMark;',
  '@/v2/live/media': `export const AiLine = () => null, EditField = AiLine, lenOf = (v) => v.length, thisWeek = () => ({ today: '2026-12-30' }), useClassId = () => globalThis.kept.cls, useKids = () => ({ data: [] });`,
  '@/v2/live/RecordSheet': 'export default () => null;', '@/v2/live/SentNotesV2': 'export const CommonNote = () => null, NotePreview = CommonNote, noteDifferences = () => [], sharedNote = () => null;',
  '@/v2/live/ThreadActions': 'export const Sheet = () => null;', '@/v2/live/HomeParts': 'export const AddButton = () => null;', '@/api/care': 'export const careDay = () => "", useCareRequests = () => ({ data: [] });',
  '@/api/feed': 'export const usePhotoUrl = () => null;',
});
const nodes = (n) => !n || typeof n !== 'object' ? [] : Array.isArray(n) ? n.flatMap(nodes) : [n, ...nodes(n.props?.children)];
const text = (n) => n == null || typeof n === 'boolean' ? '' : typeof n !== 'object' ? String(n) : Array.isArray(n) ? n.map(text).join('') : text(n.props?.children);
const all = (view, props) => nodes(draw(view, props)), named = (list, name) => list.find((n) => n.type?.name === name);
const storage = () => new (class { getItem(k) { return this[k] ?? null; } setItem(k, v) { this[k] = v; } removeItem(k) { delete this[k]; } })();
beforeEach(() => { globalThis.sessionStorage = storage(); globalThis.localStorage = storage(); globalThis.kept = { at: '/', role: 'director', cls: 'star', states: {}, sent: [], query: () => undefined }; });
afterEach(() => { delete globalThis.sessionStorage; delete globalThis.localStorage; delete globalThis.kept; });

test('[TEST] 로그인 칸이 비면 서버에 묻지 않고 무엇을 적을지 알려요', () => {
  sessionStorage.setItem('splash', '1'); kept.role = null;
  const form = named(all(LoginPage), 'LoginForm'), view = () => all(form.type, form.props);
  const submit = () => view().find((n) => n.type === 'form').props.onSubmit({ preventDefault() {} }), alert = () => text(view().find((n) => n.props.role === 'alert'));
  const type = (at, value) => view().filter((n) => n.type === 'input')[at].props.onChange({ target: { value } });
  submit(); assert.equal(alert(), '아이디를 적어 주세요.');
  type(0, 'star01'); submit(); assert.equal(alert(), '비밀번호를 적어 주세요.');
  assert.deepEqual(kept.sent, []);
  type(1, 'pw'); submit(); assert.deepEqual(kept.sent, [['star01', 'pw']]);
});

test('[TEST] 초대 코드는 누구 것인지 같이 보이고, 다음 번호를 쓰기 시작하면 사라져요', () => {
  const view = () => all(InvitesPage), input = () => view().find((n) => n.type === 'input').props, note = () => text(named(view(), 'DevNote'));
  const invite = () => { input().onChange({ target: { value: '01012345678' } }); view().find((n) => n.type === 'form').props.onSubmit({ preventDefault() {} }); };
  invite(); assert.match(note(), /01012345678 선생님 초대 코드는 123456/);
  input().onChange({ target: { value: '010' } }); assert.equal(note(), '');
  invite(); view().find((n) => n.props['aria-pressed'] === false).props.onClick(); assert.equal(note(), '');
});

test('[TEST] 폰이 기억하던 초안이 서버에 없으면 잊고 자료부터 다시 시작해요', () => {
  const key = 'yuchion.v2.pendingDraft.star.2026-12-30';
  const run = (status) => { kept.states = {}; sessionStorage.setItem(key, 'gone');
    kept.query = ([name]) => name === 'v2-draft' ? { error: Object.assign(Object.create(ApiError.prototype), { status }), isError: true } : { data: [], refetch() {} };
    const step = named(all(NotesFlowV2), 'ActivityStep'), draft = named(all(step.type, step.props), 'DraftProgress'); all(draft.type, draft.props);
    return [sessionStorage.getItem(key), !!named(all(NotesFlowV2), 'SourceStep')]; };
  assert.deepEqual(run(500), ['gone', false]); /* 잠깐 끊긴 것이면 그대로 두고 다시 확인할 수 있다 */
  assert.deepEqual(run(404), [null, true]);
});

test('[TEST] 알림장 준비물은 쓴 반에만 남아요', () => {
  kept.query = () => ({ data: [], refetch() {} });
  const open = (cls) => { kept.cls = cls; kept.states = {}; const step = named(all(NotesFlowV2), 'SourceStep'); return () => all(step.type, step.props).find((n) => n.props.id === 'note-supplies').props; };
  open('star')().onChange({ target: { value: '물통' } });
  assert.deepEqual([open('sun')().value, open('star')().value], ['', '물통']);
});
