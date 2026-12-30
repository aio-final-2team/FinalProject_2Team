import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, getRefresh, refreshSession, serverUp, setRefresh, setToken, type Refreshed } from "@/api/client";
import { switchMembership, type AccountInfo, type LoginOut, type Membership } from "@/api/account";
import type { Role } from "@/domain/types";
import { RestoreFailed } from "@/components/RestoreFailed";
import { dropPush } from "./push";
import { DRAFT_PREFIX } from "@/lib/draft";
import { clearTrackedDrafts } from "@/lib/draftGuard";
import { BUS_RUN_KEY } from "@/lib/busRun";
import { clearPick } from "@/lib/parentChildPick";

/** 로그인한 사람 (API 3.8 POST /auth/login, GET /me) */
export type SessionUser = { id: string; role: Role; display_name: string; org_id: string; classroom_ids: string[]; consents_complete?: boolean; /** 담임 반 이름 (#439). 서버가 주기 전에는 없다 */ classrooms?: { id: string; name: string }[] };
/** 휴대폰 번호로 만든 계정. 소속(원)이 아직 없어도 계정은 있다. 시연 아이디로 들어온 사람은 계정이 없다 */
export type AccountSession = { token: string; info: AccountInfo; memberships: Membership[] };

type Session = {
  role: Role | null;
  user: SessionUser | null;
  account: AccountSession | null;
  /** 로그인한다. 소속이 있으면 그 사람을, 계정만 있고 소속이 없으면 null을 돌려준다 */
  signIn: (loginId: string, password: string) => Promise<SessionUser | null>;
  /** 로그인·소속 바꾸기·원 열기·선생님 가입처럼 서버가 로그인 응답을 돌려주는 곳에서 세션을 바꾼다 */
  acceptLogin: (r: LoginOut) => SessionUser | null;
  /** 가입 직후 계정만 있는 세션을 시작한다 */
  startAccount: (a: AccountSession) => void;
  switchTo: (userId: string) => Promise<SessionUser | null>;
  signOut: () => void;
  /** 필수 동의를 마쳤는지 바꾼다 (동의 저장 후 true, 서버가 CONSENT_REQUIRED로 막으면 false) */
  setConsentsComplete: (done: boolean) => void;
};
const Ctx = createContext<Session>({ role: null, user: null, account: null, signIn: async () => Promise.reject(), acceptLogin: () => null, startAccount: () => {}, switchTo: async () => Promise.reject(), signOut: () => {}, setConsentsComplete: () => {} });
const KEY = "yuchion.user";
const ACCOUNT_KEY = "yuchion.account";
/** 로고 모션을 이미 봤는지(이번 방문). 로그아웃하면 지워서 로그인 화면이 모션부터 다시 시작한다 */
export const SPLASH_KEY = "yuchion.splash";

function read(): SessionUser | null {
  try {
    const v = sessionStorage.getItem(KEY);
    return v ? (JSON.parse(v) as SessionUser) : null;
  } catch {
    return null;
  }
}

/** 저장된 로그인 사람(앱이 꺼졌다 켜지면 없다). 폰 알림 준비와 알림 누름 이동이 쓴다 */
export const savedUser = read;

function readAccount(): AccountSession | null {
  try {
    const v = sessionStorage.getItem(ACCOUNT_KEY);
    return v ? (JSON.parse(v) as AccountSession) : null;
  } catch {
    return null;
  }
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<SessionUser | null>(read);
  const [account, setAccount] = useState<AccountSession | null>(readAccount);
  /* 탭·앱을 다시 열었는데 이번 탭 로그인이 없고 재발급 토큰이 있으면, 로그인 화면 대신 먼저 복원을 시도한다(#444) */
  const [restoring, setRestoring] = useState(() => !read() && !!getRefresh());
  /* 복원이 끊김·서버 오류로 실패했을 때의 오류. 로그인이 풀린 것이 아니라서 로그인 화면으로 보내지 않는다 */
  const [restoreError, setRestoreError] = useState<unknown>(null);
  /* 계정이 바뀌면 화면 캐시(목록·사진)를 비운다. 같은 탭에서 다른 원으로 들어가도 앞 원 데이터가 보이지 않게 */
  const qc = useQueryClient();
  const keepAccount = (a: AccountSession | null) => {
    try {
      if (a) sessionStorage.setItem(ACCOUNT_KEY, JSON.stringify(a));
      else sessionStorage.removeItem(ACCOUNT_KEY);
    } catch {
      /* 저장이 막혀도 이번 화면에서는 동작한다 */
    }
    setAccount(a);
  };
  /* 다음 사람에게 앞사람 자료가 보이지 않게 비운다. 운행은 서버가 기억해서 본인이 다시 들어오면 이어진다 */
  const clearV2Session = (keepUserId?: string | null) => {
    try {
      const keys = typeof sessionStorage.length === "number" && typeof sessionStorage.key === "function"
        ? Array.from({ length: sessionStorage.length }, (_, i) => sessionStorage.key(i)).filter((k): k is string => !!k)
        : Object.keys(sessionStorage);
      for (const k of keys) {
        if (!k.startsWith("yuchion.v2.") && !k.startsWith("yuchion.ask.")) continue;
        if (!keepUserId || !(k.includes(`.${keepUserId}.`) || k.endsWith(`.${keepUserId}`))) {
          sessionStorage.removeItem(k);
        }
      }
    } catch {
      /* 무시 */
    }
  };
  const forget = (keepUserId?: string | null) => {
    qc.clear();
    if (!keepUserId) clearPick();
    try {
      localStorage.removeItem(BUS_RUN_KEY);
      if (!keepUserId) {
        for (const k of Object.keys(localStorage)) if (k.startsWith("yuchion.cardDraft.")) localStorage.removeItem(k);
      }
    } catch { /* 저장이 막히면 남은 것도 없다 */ }
    clearV2Session(keepUserId);
  };
  const acceptLogin = (r: LoginOut, clearCache = true) => {
    const previous = read();
    const u = (r.user as SessionUser | null) ?? null;
    const sameSession = !!previous && !!u && previous.id === u.id && JSON.stringify(previous.classroom_ids) === JSON.stringify(u.classroom_ids);
    const switched = !!previous && !sameSession;
    /* 로그아웃 없이 다른 계정·소속으로 바뀌거나 담임 반이 바뀌면 이전 계정의 v2·ask 대화를 즉시 지운다 */
    if (switched) forget();
    else if (clearCache) {
      forget(u?.id);
      if (!previous) clearPick();
    } else if (u?.id) clearV2Session(u.id);
    setToken(r.access_token);
    if (r.refresh_token !== undefined) setRefresh(r.refresh_token, r.refresh_expires_at);
    try {
      if (u) sessionStorage.setItem(KEY, JSON.stringify(u));
      else sessionStorage.removeItem(KEY);
    } catch {
      /* 무시 */
    }
    setUser(u);
    keepAccount(r.account_token && r.account ? { token: r.account_token, info: r.account, memberships: r.memberships ?? [] } : null);
    return u;
  };
  const membership = useQuery({
    queryKey: ["session-user", user?.id], enabled: user?.role === "teacher",
    queryFn: () => api<{ user: SessionUser }>("/api/v1/me"),
    refetchInterval: 15_000, refetchOnMount: "always", refetchOnWindowFocus: "always",
  });
  useEffect(() => {
    const next = membership.data?.user, current = read();
    if (!next || !current || next.id !== current.id || next.id !== user?.id) return;
    if (JSON.stringify([current.classroom_ids, current.classrooms]) === JSON.stringify([next.classroom_ids, next.classrooms])) return;
    forget();
    try { sessionStorage.setItem(KEY, JSON.stringify(next)); } catch { /* 이번 화면에는 반영해요 */ }
    setUser(next);
  }, [membership.data, user?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const signIn = async (login_id: string, password: string) => acceptLogin(await api<LoginOut>("/api/v1/auth/login", { method: "POST", body: JSON.stringify({ login_id, password }) }));
  const switchTo = async (userId: string) => {
    const r = await switchMembership(userId);
    /* 소속 토큰으로 바꿨을 때는 서버가 계정 토큰을 다시 주지 않을 수 있어 앞의 계정 정보를 이어 쓴다 */
    return acceptLogin({ ...r, account_token: r.account_token ?? account?.token ?? null, account: r.account ?? account?.info ?? null, memberships: r.memberships?.length ? r.memberships : account?.memberships });
  };
  useEffect(() => {
    if (!restoring) return;
    refreshSession().then(
      (r) => {
        if (r) acceptLogin(r as unknown as LoginOut, false);
        setRestoreError(null);
        setRestoring(false);
      },
      (e: unknown) => {
        setRestoreError(e ?? new Error());
        setRestoring(false);
      },
    );
  }, [restoring]); // eslint-disable-line react-hooks/exhaustive-deps
  /* 인터넷이나 서버가 돌아오면 누르지 않아도 다시 시도한다. 서버는 알려 주지 않으니 화면을 보고 있는 동안 10초마다 물어본다 */
  useEffect(() => {
    if (!restoreError || restoring) return;
    let on = true;
    const again = () => { if (on) setRestoring(true); };
    window.addEventListener("online", again);
    const timer = window.setInterval(() => { if (!document.hidden) void serverUp().then((up) => up && again()); }, 10_000);
    return () => { on = false; window.removeEventListener("online", again); window.clearInterval(timer); };
  }, [restoreError, restoring]);
  /* 다른 요청이 재발급하면 최신 사용자·계정 정보로 맞춘다 */
  useEffect(() => {
    const h = (e: Event) => acceptLogin((e as CustomEvent<Refreshed>).detail as unknown as LoginOut, false);
    window.addEventListener("yuchion:session-refreshed", h);
    return () => window.removeEventListener("yuchion:session-refreshed", h);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const setConsentsComplete = (done: boolean) =>
    setUser((u) => {
      if (!u) return u;
      const next = { ...u, consents_complete: done };
      try {
        sessionStorage.setItem(KEY, JSON.stringify(next));
      } catch {
        /* 무시 */
      }
      return next;
    });
  /* 서버가 필수 동의 없이 쓰기를 막으면(403 CONSENT_REQUIRED) 동의 화면으로 보낸다 */
  useEffect(() => {
    const h = () => setConsentsComplete(false);
    window.addEventListener("yuchion:consent-required", h);
    return () => window.removeEventListener("yuchion:consent-required", h);
  }, []);
  /* 로그인이 만료되면(401) 저장된 로그인을 지워 로그인 화면으로 돌아간다 */
  useEffect(() => {
    const h = () => signOut();
    window.addEventListener("yuchion:session-expired", h);
    return () => window.removeEventListener("yuchion:session-expired", h);
  });
  /* 앱을 보고 있을 때 폰 알림이 오면 폰에는 띄우지 않고 앱 안 목록·숫자만 새로고침한다 */
  useEffect(() => {
    const h = () => void qc.invalidateQueries();
    window.addEventListener("yuchion:push-received", h);
    return () => window.removeEventListener("yuchion:push-received", h);
  }, [qc]);
  const signOut = () => {
    dropPush(); /* 토큰이 아직 살아 있을 때 서버에서 이 폰을 먼저 지운다. 실패해도 로그아웃은 된다 */
    clearTrackedDrafts();
    forget();
    setToken(null);
    setRefresh(null);
    try {
      sessionStorage.removeItem(KEY);
      sessionStorage.removeItem(ACCOUNT_KEY);
      sessionStorage.removeItem(SPLASH_KEY);
      clearV2Session();
      /* 쓰다 만 학부모 요청 글과 받은함 임시 글·뺀 근거는 같은 폰의 다음 사용자에게 보이면 안 된다(QA 2차) */
      for (const k of Object.keys(localStorage)) if (k.startsWith("yuchion.newRequest") || k.startsWith(DRAFT_PREFIX) || k.startsWith("yuchion.cardDraft.") || k.startsWith("yuchion.input.") || k.startsWith("yuchion.plainOk.")) localStorage.removeItem(k);
    } catch {
      /* 무시 */
    }
    setUser(null);
    setAccount(null);
    setRestoreError(null);
  };
  if (restoreError) return <RestoreFailed error={restoreError} retrying={restoring} onRetry={() => setRestoring(true)} onOther={signOut} />;
  /* 복원하는 동안은 로그인 화면으로 튕기지 않게 잠깐 비워 둔다(재발급 한 번, 20초 안) */
  if (restoring) return null;
  return <Ctx.Provider value={{ role: user?.role ?? null, user, account, signIn, acceptLogin, startAccount: keepAccount, switchTo, signOut, setConsentsComplete }}>{children}</Ctx.Provider>;
}

export const useSession = () => useContext(Ctx);
export const HOME: Record<Role, string> = { parent: "/parent/home", teacher: "/teacher/home", director: "/director/overview" };
/** 모의 API 데모 계정 (contracts/mock_api/README.md). 비밀번호는 모의 API 전용 값 */
export const DEMO_ACCOUNTS: Record<Role, string> = { parent: "parent01", teacher: "teacher01", director: "director01" };
export const DEMO_PASSWORD = "demo1234";
