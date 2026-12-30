import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { fixture } from './render.mjs';

const flush = () => new Promise((r) => setImmediate(r));

async function mountCallback({ role, accountId = 'acc-me', search, savedIntent, kakaoLoginImpl, kakaoLinkImpl }) {
  const state = {
    states: [],
    refs: [],
    effects: [],
    sIdx: 0,
    rIdx: 0,
    navs: [],
    toasts: [],
    accepted: [],
    saved: savedIntent,
  };
  globalThis.__kc = {
    role,
    account: accountId ? { info: { id: accountId } } : null,
    sp: new URLSearchParams(search),
    getStates: () => state,
    kakaoLogin: kakaoLoginImpl,
    kakaoLink: kakaoLinkImpl ?? (async () => {}),
    readIntent: () => state.saved,
    writeIntent: (v) => { state.saved = v; },
    nav: (to, opts) => state.navs.push({ to, opts }),
    toast: (t) => state.toasts.push(t),
    acceptLogin: (r) => { state.accepted.push(r); return r.user ?? null; },
  };

  const { render } = await fixture(`
    import { renderToStaticMarkup } from 'react-dom/server';
    import { KakaoCallback } from '@/features/account/KakaoCallback';
    export const render = () => renderToStaticMarkup(<KakaoCallback />);
  `, {
    react: `
      export const Fragment = Symbol.for('react.fragment');
      export const useState = (init) => {
        const s = globalThis.__kc.getStates();
        const i = s.sIdx++;
        if (!(i in s.states)) s.states[i] = typeof init === 'function' ? init() : init;
        return [s.states[i], (v) => { s.states[i] = typeof v === 'function' ? v(s.states[i]) : v; }];
      };
      export const useRef = (init) => {
        const s = globalThis.__kc.getStates();
        const i = s.rIdx++;
        if (!(i in s.refs)) s.refs[i] = { current: init };
        return s.refs[i];
      };
      export const useEffect = (fn) => {
        globalThis.__kc.getStates().effects.push(fn);
      };
    `,
    'react-router': `
      export const Link = ({ to, children }) => <a href={to}>{children}</a>;
      export const useSearchParams = () => [globalThis.__kc.sp];
      export const useNavigate = () => globalThis.__kc.nav;
    `,
    '@/api/account': `
      export const kakaoLogin = (...args) => globalThis.__kc.kakaoLogin(...args);
      export const kakaoLink = (...args) => globalThis.__kc.kakaoLink(...args);
    `,
    '@/app/session': `
      export const HOME = { parent: '/parent/home', teacher: '/teacher/home', director: '/director/overview' };
      export const useSession = () => ({
        role: globalThis.__kc.role,
        account: globalThis.__kc.account,
        acceptLogin: globalThis.__kc.acceptLogin,
      });
    `,
    '@/components/Dock': `export const LinkButton = ({ to, children }) => <a data-btn="1" href={to}>{children}</a>;`,
    '@/components/Toast': `export const useToast = () => globalThis.__kc.toast;`,
    '@/features/account/ui': `
      export const AccountShell = ({ title, back, children }) => (
        <section data-title={title} data-back={back?.to} data-back-label={back?.label}><h1>{title}</h1>{children}</section>
      );
      export const FormError = ({ children }) => children ? <p role="alert">{children}</p> : null;
      export const errMsg = (e) => e?.message ?? '서버 오류';
    `,
    '@/features/account/kakao': `
      export const appReturnUrl = () => null;
      export const kakaoIntent = {
        read: () => globalThis.__kc.readIntent(),
        write: (v) => globalThis.__kc.writeIntent(v),
      };
    `,
  });

  const draw = () => { state.sIdx = 0; state.rIdx = 0; state.effects = []; return render(); };
  draw();
  for (const fn of state.effects) fn();
  await flush();
  await flush();
  const html = draw();
  delete globalThis.__kc;
  return { html, state };
}

const linkIntent = { intent: 'link', state: 'st1', redirect: 'https://team.test/auth/kakao/callback' };
const loginIntent = { intent: 'login', state: 'st2', redirect: 'https://team.test/auth/kakao/callback' };

test('[TEST] 보호자 카카오 연결 성공 시 새 계정 화면(/parent/all/account)으로 이동', async () => {
  const { state } = await mountCallback({
    role: 'parent',
    search: 'code=c1&state=st1',
    savedIntent: linkIntent,
    kakaoLoginImpl: async () => ({ kakao_link_token: 'tok', nickname: '[TEST]' }),
  });
  assert.deepEqual(state.navs, [{ to: '/parent/all/account', opts: { replace: true } }]);
  assert.equal(state.toasts[0]?.title, '카카오를 연결했어요');
  assert.equal(state.saved, null);
});

for (const role of ['teacher', 'director']) {
  test(`[TEST] ${role} 카카오 연결 성공 시 /account로 이동`, async () => {
    const { state } = await mountCallback({
      role,
      search: 'code=c1&state=st1',
      savedIntent: linkIntent,
      kakaoLoginImpl: async () => ({ kakao_link_token: 'tok', nickname: '[TEST]' }),
    });
    assert.deepEqual(state.navs, [{ to: '/account', opts: { replace: true } }]);
  });
}

test('[TEST] 보호자 카카오 연결 취소 시 /parent/all/account로 돌아가고 가입/로그인 문구가 없다', async () => {
  const { html, state } = await mountCallback({
    role: 'parent',
    search: 'error=access_denied&state=st1',
    savedIntent: linkIntent,
    kakaoLoginImpl: async () => { throw new Error('should not call'); },
  });
  assert.equal(state.saved, null);
  assert.match(html, /data-title="카카오를 연결하지 못했어요"/);
  assert.match(html, /카카오 연결을 취소했어요\./);
  assert.match(html, /data-back="\/parent\/all\/account"/);
  assert.match(html, /href="\/parent\/all\/account">계정 관리로 돌아가기<\/a>/);
  assert.doesNotMatch(html, /href="\/login"/);
  assert.doesNotMatch(html, /휴대폰 번호로 가입하기/);
});

for (const role of ['teacher', 'director']) {
  test(`[TEST] ${role} 카카오 연결 실패(409) 시 /account로 돌아가고 로그인/가입 링크가 없다`, async () => {
    const { html } = await mountCallback({
      role,
      search: 'code=c1&state=st1',
      savedIntent: linkIntent,
      kakaoLoginImpl: async () => ({ kakao_link_token: 'tok', nickname: '[TEST]' }),
      kakaoLinkImpl: async () => { throw Object.assign(new Error('이미 다른 계정에 연결한 카카오예요.'), { status: 409 }); },
    });
    assert.match(html, /data-title="카카오를 연결하지 못했어요"/);
    assert.match(html, /이미 다른 계정에 연결한 카카오예요\./);
    assert.match(html, /data-back="\/account"/);
    assert.match(html, /href="\/account">계정 관리로 돌아가기<\/a>/);
    assert.doesNotMatch(html, /href="\/login"/);
    assert.doesNotMatch(html, /휴대폰 번호로 가입하기/);
  });
}

for (const [role, expected] of [['parent', '/parent/all/account'], ['teacher', '/account'], ['director', '/account']]) {
  test(`[TEST] ${role} 연결 시도 시 이미 본인 계정에 연결된 카카오면 세션을 덮어쓰지 않고 계정 화면으로 이동`, async () => {
    const { state } = await mountCallback({
      role,
      accountId: 'acc-me',
      search: 'code=c1&state=st1',
      savedIntent: linkIntent,
      kakaoLoginImpl: async () => ({ access_token: 'a', user: { id: 'u1', role }, account: { id: 'acc-me' } }),
    });
    assert.equal(state.accepted.length, 0);
    assert.equal(state.toasts[0]?.title, '이미 연결된 카카오예요');
    assert.deepEqual(state.navs, [{ to: expected, opts: { replace: true } }]);
  });
}

test('[TEST] 연결 시도 시 다른 계정에 연결된 카카오면 세션을 바꾸지 않고 오류를 보여 준다', async () => {
  const { html, state } = await mountCallback({
    role: 'parent',
    accountId: 'acc-me',
    search: 'code=c1&state=st1',
    savedIntent: linkIntent,
    kakaoLoginImpl: async () => ({ access_token: 'other', user: { id: 'u-other', role: 'teacher' }, account: { id: 'acc-other' } }),
  });
  assert.equal(state.accepted.length, 0);
  assert.equal(state.navs.length, 0);
  assert.match(html, /이미 다른 계정에 연결된 카카오예요\./);
  assert.match(html, /href="\/parent\/all\/account">계정 관리로 돌아가기<\/a>/);
});

test('[TEST] 일반 카카오 로그인 흐름(성공·미연결·취소)은 기존대로 유지', async () => {
  const ok = await mountCallback({
    role: null,
    accountId: null,
    search: 'code=c1&state=st2',
    savedIntent: loginIntent,
    kakaoLoginImpl: async () => ({ access_token: 'a', user: { id: 'u1', role: 'parent' }, account: { id: 'acc-1' } }),
  });
  assert.equal(ok.state.accepted.length, 1);
  assert.deepEqual(ok.state.navs, [{ to: '/parent/home', opts: { replace: true } }]);

  const unlinked = await mountCallback({
    role: null,
    accountId: null,
    search: 'code=c1&state=st2',
    savedIntent: loginIntent,
    kakaoLoginImpl: async () => ({ kakao_link_token: 'tok', nickname: '[TEST]' }),
  });
  assert.equal(unlinked.state.navs[0]?.to, '/signup');

  const cancelled = await mountCallback({
    role: null,
    accountId: null,
    search: 'error=access_denied&state=st2',
    savedIntent: loginIntent,
    kakaoLoginImpl: async () => { throw new Error('should not call'); },
  });
  assert.match(cancelled.html, /data-title="카카오로 들어가지 못했어요"/);
  assert.match(cancelled.html, /href="\/login">로그인으로 돌아가기<\/a>/);
  assert.match(cancelled.html, /휴대폰 번호로 가입하기/);
});

test('[TEST] 카카오에 등록된 콜백 주소는 바꾸지 않는다', () => {
  assert.match(readFileSync('src/features/account/kakao.ts', 'utf8'), /const CALLBACK = "\/auth\/kakao\/callback";/);
  assert.match(readFileSync('src/app/router.tsx', 'utf8'), /path: "\/auth\/kakao\/callback"/);
});
