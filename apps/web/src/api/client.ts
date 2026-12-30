const BASE = import.meta.env.VITE_API_BASE_URL ?? "";
const TOKEN_KEY = "yuchion.token";
/** 로그인 유지(#444): 30일 재발급 토큰. 탭·앱을 닫아도 남도록 localStorage에 둔다 */
const REFRESH_KEY = "yuchion.refresh";

/** crypto.randomUUID는 https·localhost에서만 있다. 같은 와이파이 주소(http://192.168...)로 열어도 되게 대신할 값을 만든다 */
export function uuid(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

/** 서버 오류 형식: { error: { code, message, details } } (API 설계 문서 1.4) */
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public code?: string,
    public details?: unknown,
  ) {
    super(message);
  }
}

/**
 * 서버 쪽 문제인지, 이 기기의 인터넷 문제인지. 앱은 서버와 주소가 달라 서버가 멈춘 502도 끊김(TypeError)으로 받는다.
 * 그래서 기기가 인터넷에 붙어 있으면 서버 문제로 본다.
 */
export const isServerDown = (e: unknown) => (e instanceof ApiError ? e.status >= 500 : e instanceof TypeError && navigator.onLine);

/** 서버가 다시 답하는지 조용히 물어본다 */
export const serverUp = () => fetch(`${BASE}/health`, { signal: AbortSignal.timeout(5_000) }).then((r) => r.ok, () => false);

export function getToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(t: string | null) {
  try {
    if (t) sessionStorage.setItem(TOKEN_KEY, t);
    else sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    /* 저장이 막힌 브라우저에서도 이번 화면에서는 동작한다 */
  }
}

export function getRefresh(): string | null {
  try {
    const v = JSON.parse(localStorage.getItem(REFRESH_KEY) ?? "null") as { token: string; expires_at?: string } | null;
    if (!v?.token || (v.expires_at && new Date(v.expires_at).getTime() < Date.now())) return null;
    return v.token;
  } catch {
    return null;
  }
}

export function setRefresh(token: string | null | undefined, expires_at?: string | null) {
  try {
    if (token) localStorage.setItem(REFRESH_KEY, JSON.stringify({ token, expires_at }));
    else localStorage.removeItem(REFRESH_KEY);
  } catch {
    /* 저장이 막히면 로그인 유지 없이 이번 탭에서만 동작한다 */
  }
}

/** 재발급 응답은 로그인 응답과 같다(POST /auth/refresh → LoginOut). 화면(session)이 user를 받아 갱신한다 */
export type Refreshed = {
  access_token: string | null;
  refresh_token?: string | null;
  refresh_expires_at?: string | null;
  user: unknown;
  account_token?: string | null;
  account?: unknown;
  memberships?: unknown[];
};
let refreshing: Promise<Refreshed | null> | null = null;
/**
 * 재발급 토큰으로 출입 토큰을 새로 받는다. 동시에 난 401은 한 번의 재발급을 같이 기다린다.
 * 성공하면 새 토큰을 저장하고 'yuchion:session-refreshed'로 알린다. 로그인이 만료됐으면(401·403) 재발급 토큰을 지우고 null.
 * 끊김·시간 초과·서버 오류는 만료가 아니다. 재발급 토큰을 그대로 두고 오류를 던져, 부른 쪽이 '다시 시도'를 보여 주게 한다.
 */
export function refreshSession(): Promise<Refreshed | null> {
  if (refreshing) return refreshing;
  const token = getRefresh();
  if (!token) return Promise.resolve(null);
  refreshing = (async () => {
    try {
      const res = await fetch(`${BASE}/api/v1/auth/refresh`, { method: "POST", headers: { "Content-Type": "application/json", "X-Request-ID": uuid() }, body: JSON.stringify({ refresh_token: token }), signal: AbortSignal.timeout(20_000) });
      if (res.status === 401 || res.status === 403) {
        setRefresh(null);
        return null;
      }
      if (!res.ok) throw new ApiError(res.status, "서버가 잠시 응답하지 않아요.");
      const r = (await res.json()) as Refreshed;
      setToken(r.access_token);
      setRefresh(r.refresh_token ?? token, r.refresh_expires_at);
      window.dispatchEvent(new CustomEvent("yuchion:session-refreshed", { detail: r }));
      return r;
    } finally {
      refreshing = null;
    }
  })();
  return refreshing;
}

/** 실패해도 상관없는 요청(로그아웃 때 폰 알림 해제). 401이 와도 로그인 만료 처리를 건드리지 않는다 */
export function sendQuietly(path: string, body: unknown, token: string) {
  void fetch(`${BASE}${path}`, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` }, body: JSON.stringify(body), signal: AbortSignal.timeout(5_000) }).catch(() => {});
}

/** onStatus: 201과 200처럼 성공끼리도 뜻이 다른 응답을 가를 때 쓴다 */
export async function api<T>(path: string, init?: RequestInit & { onStatus?: (status: number) => void }, retried = false): Promise<T> {
  const token = getToken();
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    /* 20초 안에 응답이 없으면 끊어서 화면이 '시간 초과' 상태를 보여 줄 수 있게 한다 (DOMException TimeoutError). 파일 올리기는 60초 */
    signal: init?.signal ?? AbortSignal.timeout(init?.body instanceof FormData ? 60_000 : 20_000),
    headers: {
      /* 파일 올리기(FormData)는 브라우저가 경계 문자열이 든 Content-Type을 직접 붙인다 */
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      "X-Request-ID": uuid(),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    let code: string | undefined;
    let message = "요청을 처리하지 못했어요.";
    let details: unknown;
    try {
      const body = await res.json();
      code = body?.error?.code;
      message = body?.error?.message ?? message;
      details = body?.error?.details;
    } catch {
      /* 본문이 JSON이 아닐 때 */
    }
    if (res.status === 403 && code === "CONSENT_REQUIRED") window.dispatchEvent(new Event("yuchion:consent-required"));
    /* 출입 토큰이 만료되면(401) 재발급 토큰으로 한 번 새로 받아 원래 요청을 한 번 다시 한다(#444).
       로그인이 만료됐으면 '다시 시도'만 되풀이하지 않고 로그인 화면으로 보낸다. 재발급이 통신 문제로 실패하면 이 요청만 실패한다.
       로그인·재발급 요청 자체의 401은 제외 */
    if (res.status === 401 && token && !path.startsWith("/api/v1/auth/")) {
      if (!retried && (await refreshSession())) return api<T>(path, init, true);
      window.dispatchEvent(new Event("yuchion:session-expired"));
    }
    throw new ApiError(res.status, message, code, details);
  }
  init?.onStatus?.(res.status);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

/** 사진 파일은 로그인 토큰이 있어야 받을 수 있어 <img src>에 주소만 넣으면 안 보인다. 토큰을 붙여 받은 뒤 임시 주소로 바꾼다 */
export async function fetchBlobUrl(path: string, retried = false): Promise<string> {
  const token = getToken();
  const res = await fetch(`${BASE}${path}`, { headers: token ? { Authorization: `Bearer ${token}` } : {}, signal: AbortSignal.timeout(30_000) });
  if (res.status === 401 && token) {
    if (!retried && (await refreshSession())) return fetchBlobUrl(path, true);
    window.dispatchEvent(new Event("yuchion:session-expired"));
  }
  if (!res.ok) throw new ApiError(res.status, "사진을 불러오지 못했어요.");
  return URL.createObjectURL(await res.blob());
}
