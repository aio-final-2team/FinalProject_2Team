import assert from 'node:assert/strict';
import { afterEach, beforeEach, test } from 'node:test';
import { fixture } from './render.mjs';

// 화면 상태와 서버 응답만 직접 주고, 무엇을 언제 지우고 남기는지는 실제 코드를 써요.
const { draw, LoginPage, InvitesPage } = await fixture(`export { InvitesPage } from '@/features/account/InvitesPage'; export { LoginPage } from '@/features/login/LoginPage';
  import {renderToStaticMarkup} from 'react-dom/server'; import {MemoryRouter} from 'react-router';
  export function draw(view, props = {}) { let tree; const Capture = () => { const s = globalThis.kept; s.i = 0; s.state = s.states[view.name] ??= []; tree = view(props); return null; };
    renderToStaticMarkup(<MemoryRouter initialEntries={[globalThis.kept.at]}><Capture/></MemoryRouter>); return tree; }`, {
  react: `export * from 'react'; export const useState = (first) => { const s = globalThis.kept, i = s.i++, state = s.state;
    if (!(i in state)) state[i] = typeof first === 'function' ? first() : first; return [state[i], (v) => { state[i] = typeof v === 'function' ? v(state[i]) : v; }]; };
    export const useEffect = (run) => { run(); }; export const useRef = (current) => ({ current });`,
  '@/app/session': `export const useSession = () => ({ role: globalThis.kept.role, user: { id: 'teacher' }, signIn: async (...x) => { globalThis.kept.sent.push(x); return { role: 'teacher' }; } });
    export const DEMO_ACCOUNTS = {}, DEMO_PASSWORD = '', HOME = {}, SPLASH_KEY = 'splash';`,
  '@/api/account': `export const RELATION_LABEL = {}, digits = (v) => v.replace(/\\D/g, ''), showPhone = (v) => v, useInvites = () => ({ data: [] }), useRevokeInvite = () => ({});
    export const useCreateInvite = () => ({ mutate: (body, { onSuccess }) => onSuccess({ dev_code: '123456', invite: { phone: body.phone } }) });`,
  '@/features/account/classrooms': 'export const useKnownClassrooms = () => ({ classes: [] }), useAllChildren = () => ({ children: [] });',
  '@/components/Icon': 'export const Icon = () => null;', '@/components/Toast': 'export const useToast = () => () => {};', '@/features/account/kakao': 'export const startKakao = () => {};', '@/assets/brand/yuchion-logo-motion.js': 'export const mountLogoMotion = () => () => {};',
  '@/components/Brand': 'export const SymbolMark = () => null, Buddy = SymbolMark, BuddyMotion = SymbolMark, Wordmark = SymbolMark, MainLogo = SymbolMark;',
});
const nodes = (n) => !n || typeof n !== 'object' ? [] : Array.isArray(n) ? n.flatMap(nodes) : [n, ...nodes(n.props?.children)];
const text = (n) => n == null || typeof n === 'boolean' ? '' : typeof n !== 'object' ? String(n) : Array.isArray(n) ? n.map(text).join('') : text(n.props?.children);
const all = (view, props) => nodes(draw(view, props)), named = (list, name) => list.find((n) => n.type?.name === name);
const storage = () => new (class { getItem(k) { return this[k] ?? null; } setItem(k, v) { this[k] = v; } removeItem(k) { delete this[k]; } })();
beforeEach(() => { globalThis.sessionStorage = storage(); globalThis.localStorage = storage(); globalThis.kept = { at: '/', role: 'director', states: {}, sent: [] }; });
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
