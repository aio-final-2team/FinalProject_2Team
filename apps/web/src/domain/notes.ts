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
  meal_photo_hidden?: boolean;
  key: ItemKey;
  label: string;
  value: string;
  source: { type: SourceType; document_id?: string | null; document_title?: string | null; request_id?: string | null; request_ids?: string[] };
  /** 투약·귀가 줄의 출처 요청 현재 상태(읽기 전용, 계약 NoteLineOut.request_status) */
  request_status?: import("./status").Status | null;
  request_statuses?: Record<string, import("./status").Status> | null;
};

/** 투약·귀가 줄의 결론 한 마디(보호자·교직원 화면 공통). 접수·확인 같은 중간 단계는 적지 않는다(12/29 성주). 상태가 없으면 null.
 *  완료 이름은 서버·투약하원 화면과 같은 '투약 완료'·'인계 완료'. rejected는 원이 돌려보낸 것과 보호자가 취소한 것을 가를 수 없어 둘 다 맞는 말로 쓴다 */
type CareState = { request_status?: string | null; request_statuses?: Record<string, string> | null };
export function careStatusText(it: { key: string } & CareState): string | null {
  if (it.request_statuses && Object.keys(it.request_statuses).length) {
    const counts = new Map<string, number>();
    for (const status of Object.values(it.request_statuses)) {
      const label = careStatusText({ key: it.key, request_status: status });
      if (label) counts.set(label, (counts.get(label) ?? 0) + 1);
    }
    /* 상태가 모두 같으면 건수를 적지 않는다. 같은 부탁을 세 번 보낸 것이지 세 번 먹인 것이 아니다 */
    return counts.size === 1 ? [...counts.keys()][0] : [...counts].map(([label, count]) => `${label} ${count}건`).join(" · ") || null;
  }
  const s = it.request_status;
  if (!s || (it.key !== "medication" && it.key !== "pickup")) return null;
  if (s === "completed") return it.key === "pickup" ? "인계 완료" : "투약 완료";
  return s === "rejected" ? "처리 안 함" : "완료 전";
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

/** 아이별 정보가 있는 알림장을 먼저, 반 공통 내용만 있는 알림장을 마지막에 둔다. 같은 묶음은 이름순이다. */
export function sortChildNotes<T extends Pick<DailyNote, "child_id" | "content">>(notes: T[], names: Record<string, string>, hasPersonalContent = (note: T) =>
  note.content.items.some((item) => !COMMON_KEYS.includes(item.key) && item.value.trim())): T[] {
  return [...notes].sort((a, b) =>
    Number(hasPersonalContent(b)) - Number(hasPersonalContent(a))
    || (names[a.child_id] ?? "").localeCompare(names[b.child_id] ?? "", "ko")
    || a.child_id.localeCompare(b.child_id),
  );
}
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
/** 자료 원문 한 줄을 사람이 읽는 글로. 표 줄은 칸을 가운뎃점으로 잇고, 굵은 글씨·목록·제목 기호는 뺀다. 글자는 바꾸지 않는다 */
export const quoteText = (s: string) => s.split("\n").filter((l) => !/^\s*\|(\s*:?-+:?\s*\|)+\s*$/.test(l)).map((l) => {
  const row = /^\s*\|(.*)\|\s*$/.exec(l);
  const line = row ? row[1].replace(/\\\|/g, "\0").split("|").map((c) => c.replace(/\0/g, "|").trim()).filter(Boolean).join(" · ") : l.replace(/^\s*(?:[-*+]|#{1,6})\s+/, "");
  return line.replace(/\*\*|__/g, "");
}).join("\n");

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

/* 보호자가 받는 알림장의 정해진 구성. 보호자 화면과 선생님의 보낸 알림장이 같이 써서 순서와 이름이 갈라지지 않는다(12/29 성주) */
const NOTE_ORDER = ["day", "child", "medication", "pickup", "inquiry", "meal", "supplies"];
/* 목록에 없는 줄 종류는 맨 위가 아니라 맨 아래로(indexOf가 -1이면 맨 위로 올라간다) */
const noteOrder = (key: string) => (NOTE_ORDER.includes(key) ? NOTE_ORDER.indexOf(key) : NOTE_ORDER.length);
export const receivedLines = <T extends { key: string; value: string }>(items: T[]) =>
  items.filter((i) => i.value?.trim()).sort((a, b) => noteOrder(a.key) - noteOrder(b.key));
export const receivedLabel = (it: { key: string; label: string }, child?: string) =>
  it.key === "day" ? "오늘 반 활동" : it.key === "child" ? `${child ? nameI(child) : "아이"} 이야기` : it.key === "meal" ? "오늘 식단"
    : it.key === "medication" || it.key === "pickup" ? "보호자 요청" : itemLabel(it);

export const isCareLine = (it: { key: string }) => it.key === "medication" || it.key === "pickup";
export const careDone = (it: CareState) => it.request_statuses && Object.keys(it.request_statuses).length
  ? Object.values(it.request_statuses).every((s) => s === "completed") : it.request_status === "completed";
/** 투약·하원 줄 글. 이름('보호자 요청')과 지금 결론이 옆에 있으면 서버가 붙이는 '투약 요청이 있었어요(아직 투약 완료 표시 전이에요)'는
 *  겹치거나 사실과 달라져 빼고 내용만 남긴다(캔버스 '감기 시럽 3ml', 12/29 성주). 상태를 못 받았으면 보낸 글 그대로 둔다 */
export const careLineText = (it: { key: string; value: string } & CareState) =>
  noMd(careStatusText(it) ? it.value.replace(/\s*\(아직 투약 완료 표시 전이에요\)/, "").replace(/ (?:투약|인계) 요청이 있었어요(?= — |$)/, "") : it.value);
/** 투약·하원 줄은 첫 줄 자리에 한 묶음으로 모은다. 나머지 줄은 하나씩 */
export function noteSections<T extends { key: string }>(items: T[]): T[][] {
  const care = items.filter(isCareLine);
  return items.flatMap((it) => (!isCareLine(it) ? [[it]] : it === care[0] ? [care] : []));
}
