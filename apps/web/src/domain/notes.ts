import { AGENT } from "@/domain/agentNames";
/** 알림장 타입 (API 설계 문서 v0.4 3.7·3.19~3.21·3.24) */

export type NoteStatus = "draft" | "needs_check" | "ready" | "sent";
export type ItemKey = "day" | "meal" | "medication" | "pickup" | "supplies" | "child";
/** 모든 가정에 같은 내용이 가는 줄. 나머지(아이의 오늘·투약·귀가·보호자 요청)는 아이별이라 담임이 확인한다 */
export const COMMON_KEYS: string[] = ["day", "meal", "supplies"];
export type SourceType = "teacher_input" | "document" | "request";
export type CheckKind =
  | "not_in_memo"
  | "sensitive"
  | "other_child"
  | "date_check"
  | "absent"
  | "draft_failed"
  | "check_failed"
  | "request_missed"
  | "return_limit";

export type NoteItem = {
  key: ItemKey;
  label: string;
  value: string;
  source: { type: SourceType; document_id?: string | null; document_title?: string | null; request_id?: string | null };
  /** 투약·귀가 줄의 출처 요청 현재 상태(읽기 전용, 계약 NoteLineOut.request_status) */
  request_status?: import("./status").Status | null;
};

/** 투약·귀가 줄 처리 상태 한 마디(교직원 화면). 상태가 없으면 null */
export function careStatusText(it: { key: string; request_status?: string | null }): string | null {
  const s = it.request_status;
  if (!s || (it.key !== "medication" && it.key !== "pickup")) return null;
  const what = it.key === "pickup" ? "하원" : "투약";
  if (s === "completed") return `${what} 완료`;
  if (s === "rejected") return "반려";
  if (s === "on_hold") return "보류";
  if (s === "assigned" || s === "approved" || s === "awaiting_review" || s === "sent_or_booked") return "확인함";
  return "접수";
}

export type ActivitySource = "teacher_text" | "daily_record" | "photo" | "teacher";
export type ActivityItem = {
  /** 후보 선택·복원 번호. 기기 임시 저장에만 남기고 초안 본문에는 보내지 않아요. */
  candidate_id?: string;
  title: string;
  text: string;
  sources: ActivitySource[];
  confirmed: boolean;
  cover_photo_id: string | null;
  photo_ids: string[];
  /** 선생님만 보는 확인 안내(서버 #466). 알림장에는 들어가지 않고 초안 요청에도 보내지 않는다 */
  check_note?: string | null;
};

export type OpenCheck = {
  id: string;
  item_key: ItemKey;
  kind: CheckKind;
  /** 무엇이 문제인지 한 줄(체크 에이전트나 코드가 씀). 화면 제목으로 그대로 보여 준다 */
  problem: string;
  /** 선생님이 할 일 한 줄. 없으면 null */
  action?: string | null;
  sentence: string | null;
  request_id?: string | null;
};

export type MissingField = "activity" | "observation" | "care" | "photo" | "previous_record";

export type DailyNote = {
  id: string;
  child_id: string;
  note_date: string;
  status: NoteStatus;
  content: { items: NoteItem[] };
  open_checks: OpenCheck[];
  confirmed_at: string | null;
  sent_at: string | null;
  /** 서버가 항목마다 주는 초안 작업 ID와 입력 판, 보낸 뒤 정정한 시각 (문서 3.20·3.30) */
  input_id?: string;
  version?: number;
  corrected_at?: string | null;
  /** 보낸 알림장에 학부모가 남긴 답장(문의로 접수된 것)과 준비물 확인 시각 (문서 3.34, API 62·68) */
  replies?: NoteReply[];
  supplies_checked_at?: string | null;
  /** 포토 에이전트가 연결되면 알림장에 확정된 사진만 내려준다. 연결 전 서버 응답에는 이 칸이 없어도 된다. */
  photos?: DailyNotePhoto[];
};
export type NoteReply = { request_id: string; body: string; status: string; created_at: string };
export type DailyNotePhoto = {
  photo_id: string;
  file_url: string;
  caption: string;
};

export type Child = { id: string; display_name: string; classroom_id: string; birth_date?: string | null; /** 보호자 로그인·내 정보 응답에만 온다 */ classroom_name?: string | null };
export type DraftStatus = "queued" | "running" | "succeeded" | "failed";
export type DraftJob = { input_id: string; draft_status: DraftStatus; error: { code: string; message: string } | null };

/** 교사 화면 표시 이름과 색 (디자인 시스템 1.4: 할 일=블루, 답 왔음·일반=라벤더, 완료=민트, 기다림=회색) */
export const NOTE_STATUS: Record<NoteStatus, { label: string; cls: string }> = {
  needs_check: { label: "확인 필요", cls: "text-accent" },
  draft: { label: "검사 통과", cls: "text-ink2" },
  ready: { label: "확인함", cls: "text-lav" },
  sent: { label: "보냈어요", cls: "text-ok" },
};

type CheckActions = { title: string; remove?: string; edit?: string; keep?: string };
/**
 * 확인 항목 종류(kind)는 띄울 행동 버튼만 정한다. 제목은 서버가 준 problem, 할 일은 action 문장을 그대로 쓴다.
 * title은 problem이 비었을 때만 쓰는 대체 문구다. remove=걸린 문장 빼기, edit=그 줄 고치기 열기, keep=그대로 두고 해결.
 */
export const CHECK_KIND: Record<CheckKind, CheckActions> = {
  not_in_memo: { title: "메모에 없는 말이 들어갔어요", remove: "이 문장 빼기", edit: "직접 고치기", keep: "실제로 있었던 일이에요" },
  sensitive: { title: "보내기 전에 확인할 내용이 있어요", remove: "이 문장 빼기", edit: "직접 고치기", keep: "보내도 되는 내용이에요" },
  other_child: { title: "다른 아이 이야기가 들어갔어요", remove: "이 문장 빼기", edit: "직접 고치기", keep: "그대로 두기" },
  date_check: { title: "날짜를 확인해 주세요", edit: "직접 고치기", keep: "확인했어요" },
  absent: { title: "결석한 아이예요", edit: "직접 고치기", keep: "확인했어요" },
  draft_failed: { title: "이 아이 초안을 만들지 못했어요", edit: "직접 쓰기", keep: "직접 쓰고 확인할게요" },
  check_failed: { title: "검사를 하지 못했어요", edit: "직접 고치기", keep: "직접 읽고 확인했어요" },
  request_missed: { title: "보호자 요청이 빠졌어요", keep: "넣지 않기" },
  return_limit: { title: `${AGENT.note}가 고쳐도 남은 문제가 있어요`, edit: "직접 고치기", keep: "직접 확인했어요" },
};
/** 화면이 모르는 종류: 제목은 problem, 버튼은 일반 확인 */
export const GENERAL_CHECK: CheckActions = { title: "선생님 확인이 필요해요", edit: "직접 고치기", keep: "확인했어요" };
export const checkActions = (c: OpenCheck): CheckActions => CHECK_KIND[c.kind] ?? GENERAL_CHECK;
export const checkTitle = (c: OpenCheck) => c.problem?.trim() || checkActions(c).title;

/** 서버는 투약 줄과 귀가 줄 이름을 둘 다 "보호자 요청"으로 준다. 무슨 요청인지 알 수 있게 종류로 바꾼다 */
export const itemLabel = (it: { key: string; label: string }) => (it.key === "medication" ? "투약" : it.key === "pickup" ? "하원" : it.label);

export const SOURCE_LABEL: Record<SourceType, string> = {
  teacher_input: "선생님 기록 기반",
  document: "원 자료 기반",
  request: "보호자 요청 기반",
};

/** 한국 날짜 YYYY-MM-DD. 초안은 오늘 또는 지난날만 만들 수 있다 */
export function todayKST(): string {
  const d = new Date(Date.now() + 9 * 3600_000);
  return d.toISOString().slice(0, 10);
}

/** 알림장 항목 글에 섞여 오는 마크다운 강조(**)를 화면에서는 걷어 낸다. 고치기 입력칸에는 원문을 그대로 둔다 */
export const noMd = (s: string) => s.replace(/\*\*/g, "");

export function dateLabel(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  const w = ["일요일", "월요일", "화요일", "수요일", "목요일", "금요일", "토요일"][new Date(y, m - 1, d).getDay()];
  return `${m}월 ${d}일 ${w}`;
}

/** 이름 뒤 조사: 가온 → 가온이 */
export function nameI(n: string): string {
  const c = n.charCodeAt(n.length - 1);
  return c >= 0xac00 && c <= 0xd7a3 && (c - 0xac00) % 28 !== 0 ? `${n}이` : n;
}
