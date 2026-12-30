import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "./client";
import type { Role } from "@/domain/types";

/**
 * 계정·가입·초대·원 열기 API (서버 모듈 accounts, API 3.56~3.64).
 * 계정 토큰(가입 직후·소속이 아직 없는 사람)이 필요한 호출은 token을 넘기고,
 * 소속 토큰으로 되는 호출은 token 없이 부른다(기본 Authorization을 쓴다).
 */
export type Membership = { user_id: string; org_id: string; org_name: string; role: Role };
export type AccountInfo = { id: string; phone: string; display_name: string };
export type SignupOut = { account_token: string; account: AccountInfo; memberships: Membership[]; pending_invites: number };

const as = (token?: string | null): RequestInit => (token ? { headers: { Authorization: `Bearer ${token}` } } : {});
const post = <T,>(path: string, body: unknown, token?: string | null) => api<T>(`/api/v1${path}`, { method: "POST", body: JSON.stringify(body), ...as(token) });

/** 010-1234-5678처럼 보여 주던 번호에서 숫자만 남긴다 */
export const digits = (s: string) => s.replace(/\D/g, "");
export const showPhone = (p: string) => {
  const d = digits(p);
  return d.length === 11 ? `${d.slice(0, 3)}-${d.slice(3, 7)}-${d.slice(7)}` : p;
};

export const phoneStart = (phone: string) => post<{ dev_code?: string | null }>("/auth/phone/start", { phone: digits(phone) });
export const phoneVerify = (phone: string, code: string) => post<{ phone_token: string }>("/auth/phone/verify", { phone: digits(phone), code });
export const signup = (b: { phone_token: string; display_name: string; password?: string; kakao_link_token?: string }) => post<SignupOut>("/auth/signup", b);

/** 원 찾기 (원장 가입) */
export type DirectoryOrg = { id: string; name: string; kind: "private_kindergarten" | "public_kindergarten" | "daycare"; address: string | null; region: string | null; claimed: boolean };
export const KIND_LABEL: Record<DirectoryOrg["kind"], string> = { private_kindergarten: "사립유치원", public_kindergarten: "공립유치원", daycare: "어린이집" };
export const searchOrgs = (q: string, token: string) => api<{ items: DirectoryOrg[] }>(`/api/v1/directory/orgs?q=${encodeURIComponent(q)}`, as(token)).then((r) => r.items);
export const openOrg = (b: { directory_id: string; business_no: string; opened_on: string; representative_name: string }, token: string) => post<LoginOut>("/signup/director", b, token);

/** 초대 코드로 들어오기. 선생님은 바로 소속이 생기고(201), 보호자는 담임 승인을 기다려요(202) */
export type JoinRequest = { id: string; invite_id: string; child_id: string; child_name: string; classroom_id: string; display_name: string; relation: Relation; status: "pending" | "approved" | "rejected"; created_at: string };
export type Relation = "mother" | "father" | "grandparent" | "other";
export const RELATION_LABEL: Record<Relation, string> = { mother: "엄마", father: "아빠", grandparent: "조부모", other: "그 밖의 보호자" };
export type JoinResult = { kind: "joined"; login: LoginOut } | { kind: "pending"; request: JoinRequest };
export async function joinWithCode(code: string, childBirthDate: string | null, token: string): Promise<JoinResult> {
  const res = await fetch(`${import.meta.env.VITE_API_BASE_URL ?? ""}/api/v1/signup/join`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify({ code: code.trim().toUpperCase(), child_birth_date: childBirthDate || null }),
    signal: AbortSignal.timeout(20_000),
  });
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    throw new ApiError(res.status, body?.error?.message ?? "요청을 처리하지 못했어요.", body?.error?.code, body?.error?.details);
  }
  return res.status === 202 || body?.join_request ? { kind: "pending", request: body.join_request } : { kind: "joined", login: body as LoginOut };
}

/** 로그인·소속 바꾸기·원 열기·선생님 가입이 모두 돌려주는 모양. 소속이 없으면 access_token·user가 null이에요 */
export type LoginOut = {
  access_token: string | null;
  user: { id: string; role: Role; display_name: string; org_id: string; classroom_ids: string[]; consents_complete?: boolean; classrooms?: { id: string; name: string }[] } | null;
  children: { id: string; display_name: string; classroom_id: string }[];
  account_token?: string | null;
  account?: AccountInfo | null;
  refresh_token?: string | null;
  refresh_expires_at?: string | null;
  memberships?: Membership[];
};
export const switchMembership = (userId: string) => post<LoginOut>("/auth/switch", { user_id: userId });

/** 초대 */
export type Invite = { id: string; kind: "teacher" | "guardian"; phone: string; child_id: string | null; relation: Relation | null; expires_at: string; used_at: string | null; revoked_at: string | null; created_at: string };
export const useInvites = () => useQuery({ queryKey: ["invites"], queryFn: () => api<{ items: Invite[] }>("/api/v1/invites").then((r) => r.items) });
export function useCreateInvite() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: { kind: "teacher" | "guardian"; phone: string; child_id?: string; relation?: Relation }) =>
      post<{ invite: Invite; dev_code?: string | null }>("/invites", { ...b, phone: digits(b.phone) }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["invites"] }),
  });
}
export function useRevokeInvite() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (id: string) => api<void>(`/api/v1/invites/${id}`, { method: "DELETE" }), onSuccess: () => qc.invalidateQueries({ queryKey: ["invites"] }) });
}

/** 보호자 연결 요청(담임·원장) */
export const useJoinRequests = () => useQuery({ queryKey: ["join-requests"], queryFn: () => api<{ items: JoinRequest[] }>("/api/v1/join-requests").then((r) => r.items), refetchInterval: 30_000 });
export function useDecideJoinRequest() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) => post<{ join_request: JoinRequest }>(`/join-requests/${id}/${approve ? "approve" : "reject"}`, {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["join-requests"] }),
    onError: (e) => { if (e instanceof ApiError && e.status === 409) return qc.invalidateQueries({ queryKey: ["join-requests"] }); },
  });
}

/** 원 준비(원장): 반 만들기·담임 배정·원아 명단 */
export type Classroom = { id: string; name: string; age_group: number | null; school_year: number };
export const createClassroom = (b: { name: string; age_group: number | null; school_year: number }) => post<{ classroom: Classroom }>("/classrooms", b).then((r) => r.classroom);
export const assignStaff = (classroomId: string, userId: string, isHomeroom: boolean) =>
  api<{ staff: { classroom_id: string; user_id: string; is_homeroom: boolean } }>(`/api/v1/classrooms/${classroomId}/staff/${userId}`, { method: "PUT", body: JSON.stringify({ is_homeroom: isHomeroom }) });
/** 담임을 반에서 빼요(원장). 계정과 다른 반 배정은 그대로예요 */
export const removeStaff = (classroomId: string, userId: string) =>
  api<void>(`/api/v1/classrooms/${classroomId}/staff/${userId}`, { method: "DELETE" });
/** 아이 이름·생년월일·반을 고쳐요(원장, 담임은 자기 반 안에서). 바꿀 칸만 보내요 */
export const patchChild = (childId: string, b: { display_name?: string; birth_date?: string; classroom_id?: string }) =>
  api<{ child: { id: string; classroom_id: string; display_name: string; birth_date: string | null } }>(`/api/v1/children/${childId}`, { method: "PATCH", body: JSON.stringify(b) }).then((r) => r.child);
export const addChild = (b: { classroom_id: string; display_name: string; birth_date: string }) => post<{ child: { id: string; classroom_id: string; display_name: string; birth_date: string | null } }>("/children", b).then((r) => r.child);

/** 카카오 */
export const kakaoAuthorizeUrl = (redirectUri: string) => api<{ state: string; authorize_url: string }>(`/api/v1/auth/kakao/authorize-url?redirect_uri=${encodeURIComponent(redirectUri)}`);
export const kakaoLogin = (b: { code: string; redirect_uri: string; state: string }) => post<LoginOut | { linked: false; nickname: string; kakao_link_token: string }>("/auth/kakao", b);
export const kakaoLink = (kakao_link_token: string) => post<void>("/me/kakao", { kakao_link_token });
export const kakaoUnlink = () => api<void>("/api/v1/me/kakao", { method: "DELETE" });

/** 탈퇴: 모든 소속에서 나가고 계정을 닫아요 */
export const withdraw = (password: string | null) => api<void>("/api/v1/me", { method: "DELETE", body: JSON.stringify({ password }) });
