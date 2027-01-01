import { formatKST } from "@/domain/datetime";
import { AGENT } from "@/domain/agentNames";
import { useLiveStream } from "./stream";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { isCardReplyDone } from "@/domain/status";
import type { InboxFilter, RequestIntent, RequestType, Status } from "@/domain/status";
import type { Card, CardAction, HistoryItem, Role, Slot, Source } from "@/domain/types";
import { useSession } from "@/app/session";
import { api, uuid } from "./client";
import { term } from "@/domain/wording";

type ApiRequestType = RequestType;
type ApiInboxFilter = "unassigned" | "needs_review" | "uncertain" | "on_hold" | "in_progress" | "done";
type Person = { id: string; display_name: string; role?: "teacher" | "director" };
type Period = { start: string; end: string };
export type CardItem = {
  id: string; kind: string; status: string; status_label: string; version: number;
  request_id: string | null; request_type: ApiRequestType | null; title: string;
  urgency: string | null; risk_level: string | null; risk_category: string | null; is_urgent: boolean;
  repeat_count: number | null; check: { passed: boolean; issue_count: number } | null;
  parent_choice_count: number | null; /** 담당 반이 없으면 null. 예: 반을 맡지 않은 선생님의 답변 규칙 제안 */
  classroom: { id: string; name: string } | null; assignee: Person | null;
  due_at: string | null; is_delayed: boolean; hold_until: string | null;
  /** 요청이 있는 카드에서만 온다. 서버가 아직 안 주면 없다 */
  child_id?: string | null; child_name?: string | null; requester_name?: string | null;
  /** 슈퍼바이저 에이전트가 정한 요청 의도(알림 notice·부탁 ask). 투약·귀가는 늘 ask, 값이 없으면 표시 안 함 */
  intent?: RequestIntent | null;
  inbox_filter?: ApiInboxFilter; teacher_tab?: string | null; home_tab?: "ask" | "send" | null; is_closed?: boolean;
};
export type InboxSummary = { waiting: number; delayed: number; unassigned: number; done_today: number; reports: number; teacher_now: number; teacher_waiting: number; teacher_done: number };
export type InboxQueue = "reports" | "waiting" | "delayed" | "done_today" | "teacher_now" | "teacher_waiting" | "teacher_done" | "teacher_ask" | "teacher_send";
export const readInbox = (queue: InboxQueue, page=1, size=100, requestType?: string) =>
  api<CardList>(`/api/v1/cards?queue=${queue}&size=${size}&page=${page}${requestType ? `&request_type=${requestType}` : ""}`);
export const useInboxSummary = () => {
  const user = useSession().user;
  return useQuery({ queryKey: ["cards", "summary", user?.org_id, user?.id], enabled: !!user,
    queryFn: () => readInbox("teacher_now",1,1).then(r => r.summary), refetchInterval: 15_000 });
};
type CardList = {
  total: number; page: number; size: number; items: CardItem[];
  summary?: InboxSummary | null; counts: Record<ApiInboxFilter, number>; type_counts: Record<string, number>;
};
type CardDetail = {
  card: { is_closed?: boolean; id: string; kind: string; status: string; version: number; summary: string; after_booking?: boolean; draft: Record<string, unknown>; assignee: Person | null; check_result: { passed?: boolean; issues?: unknown[]; note?: string; attempt?: number } | null; check_attempts: number };
  request: null | { child_name?: string | null; requester_name?: string | null; id: string; type: ApiRequestType; title: string | null; body: string; status: Status; risk_level: string | null; risk_category: string | null; repeat_count: number | null; parent_confirmed_at: string | null; source_note?: { note_id: string; note_date: string } | null; classroom_id: string; created_at: string; updated_at: string };
  evidence: Array<{ document_title: string; location: string | null; effective_from: string | null; quote: string; is_current: boolean; chunk_id?: number | null; parent_visible?: boolean | null }>;
  warnings: string[];
  messages?: Array<{ id: number; sender_type: string; sender_label?: string | null; sender_role?: string | null; body: string; created_at: string }>;
  rule?: null | { id: string; reason_code: string; rule_text: string; status: string };
  parent_choices: Array<{ slot_id: number; period: Period; room: string; chosen_at: string; hold_expires_at: string }>;
  /** 보호자가 신청 때 고른 방식. 확정하면 서버가 이 방식으로 잡는다 */
  requested_mode?: "in_person" | "video" | null;
  director_instruction: null | { text: string; by: Person; at: string };
  escalation_note?: null | { text: string; by: Person; at: string };
  timeline: Array<{ action: string; actor_type: string; agent_name: string | null; created_at: string; detail?: { dispatch_id?: string; hold_id?: string; code?: string } & CancelDetail }>;
  cancellations?: { rescheduled: boolean }[];
};

/** 서버의 위험 분류 코드를 교사가 읽는 말로 바꾼다 (API RiskCategory) */
const RISK: Record<string, string> = { child_safety: "아이 안전", staff_attack: "교직원 대상 폭언", legal_external: "법적·외부 대응", privacy_leak: "개인정보 유출" };
const riskLabel = (c?: string | null) => (c ? (RISK[c] ?? c) : undefined);
export type TypeFilter = "all" | "complaint" | "consultation" | "inquiry" | "rule";
export type CardsResult = { summary?: InboxSummary | null; items: Card[]; counts: Record<InboxFilter, number>; typeCounts: Record<TypeFilter, number> };
const UI_TO_API_FILTER: Record<InboxFilter, ApiInboxFilter> = { review: "needs_review", judge: "uncertain", unassigned: "unassigned", hold: "on_hold", progress: "in_progress", done: "done" };
const API_TO_UI_FILTER: Record<ApiInboxFilter, InboxFilter> = { needs_review: "review", uncertain: "judge", unassigned: "unassigned", on_hold: "hold", in_progress: "progress", done: "done" };
const requestType = (value: ApiRequestType | null | undefined): RequestType => value ?? "inquiry";
const risk = (value: string | null | undefined) => (value === "urgent" ? "urgent" : value === "uncertain" ? "judge" : "normal") as Card["risk"];

const statusFromItem = (item: CardItem, filter: InboxFilter): Status => {
  if (filter === "unassigned") return "classified";
  if (filter === "hold") return "on_hold";
  if (filter === "done") return item.status === "rejected" ? "rejected" : "completed";
  if (item.status === "done") return "completed";
  return item.risk_level === "urgent" ? "escalated" : "awaiting_review";
};

export const cardHeading = (item: CardItem) => ({
  title: item.title || term(item.status_label),
  childName: item.child_name ?? "",
  requesterName: item.requester_name ?? undefined,
});

const cardFromItem = (item: CardItem, filter: InboxFilter): Card => ({
  id: item.id, version: item.version, kind: item.kind, inboxFilter: filter, delayed: item.is_delayed,
  requestId: item.request_id ?? "-", type: requestType(item.request_type), status: statusFromItem(item, filter), risk: risk(item.risk_level),
  urgentReason: riskLabel(item.risk_category), ...cardHeading(item), guardianName: item.requester_name ?? "보호자",
  className: item.classroom?.name ?? "", classroomId: item.classroom?.id, createdAt: item.due_at ?? new Date().toISOString(), dueAt: item.due_at ?? undefined, original: "", sources: [],
  check: item.check ? { passed: item.check.passed, note: item.check.issue_count ? `확인 항목 ${item.check.issue_count}개` : undefined } : undefined,
  repeatCount: item.repeat_count ?? undefined, escalated: item.risk_level === "urgent" || item.kind === "director_report",
  assignee: item.assignee ? { id: item.assignee.id, name: item.assignee.display_name, role: item.assignee.role } : undefined,
  assigned: !!item.assignee, slots: item.parent_choice_count ? [] : undefined, parentChoiceCount: item.parent_choice_count ?? undefined, history: [],
  intent: item.intent ?? undefined,
});

const formatPeriod = (period: Period) => formatKST(period.start, { month: "numeric", day: "numeric", weekday: "short", hour: "2-digit", minute: "2-digit" });
/** 답장 초안 이력은 document로, 코드가 만든 상담 후보는 code로 온다. */
const AGENT_NAME = new Map(Object.entries({ ...AGENT, document: AGENT.reply, code: "시스템" }));
/** 상담 취소는 보호자도 선생님도 한다. 누가 했는지, 다시 잡으려고 푼 것인지는 서버가 이력에 적어 준다 */
type CancelDetail = { cancelled_by?: "teacher" | "parent"; rescheduled?: boolean };
/** 학부모가 하는 동작. 서버는 행위자 종류를 user로만 주어서, 동작으로 학부모와 교직원을 가른다 */
const PARENT_ACTIONS = new Set(["created", "message_added", "cancelled", "care_updated", "parent_confirmed", "slots_chosen"]);
const actorName = (actor: string, agent: string | null, action: string, detail?: CancelDetail) =>
  actor === "agent" ? AGENT_NAME.get(agent ?? "") ?? "에이전트"
    : actor === "user" ? (PARENT_ACTIONS.has(action) && detail?.cancelled_by !== "teacher" ? "학부모" : "교직원") : "시스템";
/** 처리 이력의 action 코드를 교직원이 읽는 말로 바꾼다. 모르는 코드는 내부 용어를 그대로 보이지 않는다 */
const ACTION_LABEL: Record<string, string> = { created: "접수", classified: "분류", assigned: "담당 배정", drafted: "초안 작성", checked: "검사", approved: "승인", sent: "보내기", rejected: "거절", dismissed: "거절", held: "보류", resumed: "재개", escalated: "원장 보고", completed: "처리 완료", risk_reclassified: "위험 분류 변경", message_added: "글 추가", cancelled: "취소", care_updated: "입력 수정", info_requested: "보호자에게 확인 요청", booked: "상담 확정", instructed: "원장 지시", returned: "다시 확인할 글로 돌림", parent_confirmed: "보호자가 답을 확인", out_of_scope_answered: "정해진 안내를 보냄", slot_conflict_reproposed: "겹친 시간을 빼고 다시 제안", slot_hold_expired: "고른 시간의 기한이 지남", tool_failed: "처리 중 오류", consultation_reminded: "상담 알림", consultation_delay_reported: "상담 늦어짐 알림", consultation_mode_changed: "상담 방식 바꿈" };
export const actionLabel = (a: string, detail?: CancelDetail | null) => a === "cancelled" && detail?.cancelled_by ? (detail.rescheduled ? "상담 시간 다시 잡기" : "상담 취소") : ACTION_LABEL[a] ?? "처리 기록";

/** 판단 필요 카드에는 슈퍼바이저 에이전트가 쓴 이유 한 줄(card.draft.risk_reason)이 올 수 있다. 없으면 화면이 기본 문구를 쓴다 */
export type CardWithReason = Card & { riskReason?: string; hasDispatch: boolean; riskReleased: boolean; afterBooking: boolean; cancelled: boolean };

// 검토 목록에서 빠진 것만으로 해제를 판단하지 않는다. 요청 이력에서 같은 H6 보류의 해제를 확인한다.
function riskReleased(timeline: CardDetail["timeline"]) {
  const pending = new Set<string>();
  let held = false;
  for (const { action, detail } of timeline) {
    if (action === "held" && detail?.code === "H6") {
      if (!detail.hold_id) return false;
      held = true;
      pending.add(detail.hold_id);
    }
    if (action === "resumed" && detail?.hold_id) pending.delete(detail.hold_id);
  }
  return held && !pending.size;
}

const cardFromDetail = (data: CardDetail): CardWithReason => {
  const req = data.request;
  const sources: Source[] = data.evidence.map((e) => ({ doc: e.document_title, where: e.location ?? "", effective: e.effective_from ?? "", old: !e.is_current, chunkId: typeof e.chunk_id === "number" ? e.chunk_id : undefined, parentVisible: e.parent_visible ?? undefined }));
  const slots: Slot[] | undefined = data.parent_choices.length ? data.parent_choices.map((s) => ({ id: String(s.slot_id), at: formatPeriod(s.period), mode: data.requested_mode === "video" ? "화상" : "대면", picked: true })) : undefined;
  const history: HistoryItem[] = data.timeline.map((e) => ({ actorType: e.actor_type, at: e.created_at, who: actorName(e.actor_type, e.agent_name, e.action, e.detail), what: actionLabel(e.action, e.detail) }));
  const draft = typeof data.card.draft.text === "string" ? data.card.draft.text : undefined;
  return {
    id: data.card.id, version: data.card.version, kind: data.card.kind, requestId: req?.id ?? "-", sourceNote: req?.source_note ?? undefined, type: requestType(req?.type),
    status: req?.status ?? (data.card.status === "done" ? "completed" : "awaiting_review"), risk: risk(req?.risk_level),
    urgentReason: riskLabel(req?.risk_category), title: req?.title ?? data.card.summary, childName: req?.child_name ?? "", guardianName: req?.requester_name ?? "보호자", requesterName: req?.requester_name ?? undefined,
    className: "", createdAt: req?.created_at ?? new Date().toISOString(), original: req?.body ?? data.card.summary,
    summary: data.card.summary || undefined, draft: draft || undefined, sources,
    messages: data.messages?.map((m) => ({ id: m.id, author: m.sender_label ? `${m.sender_label} · ${m.sender_role === "director" ? "원장님" : "선생님"}` : undefined, fromParent: m.sender_role === "parent", from: m.sender_role === "parent" ? "parent" : m.sender_type === "agent" ? "ai" : m.sender_type === "system" ? "system" : "teacher", body: m.body, at: m.created_at })),
    rule: data.rule ? { id: data.rule.id, reasonCode: data.rule.reason_code, text: data.rule.rule_text, status: data.rule.status } : undefined,
    escalationNote: data.escalation_note ?? undefined,
    previousText: typeof data.card.draft.previous_text === "string" && data.card.draft.previous_text ? data.card.draft.previous_text : undefined,
    check: data.card.check_result ? { passed: !!data.card.check_result.passed, note: data.card.check_result.note, issues: (data.card.check_result.issues ?? []).map(issueText).filter(Boolean), attempt: data.card.check_result.attempt } : undefined,
    teacherNote: typeof data.card.draft.teacher_note === "string" && data.card.draft.teacher_note.trim() ? data.card.draft.teacher_note.trim() : undefined,
    warnings: data.warnings ?? [], noEvidence: !!data.card.draft?.no_evidence,
    afterBooking: !!data.card.after_booking, cancelled: req?.status === "rejected" && data.cancellations?.at(-1)?.rescheduled === false,
    hasDispatch: data.timeline.some((e) => !!e.detail?.dispatch_id),
    riskReleased: data.card.kind === "consult_slots" && riskReleased(data.timeline),
    riskReason: typeof data.card.draft.risk_reason === "string" && data.card.draft.risk_reason.trim() ? data.card.draft.risk_reason.trim() : undefined,
    repeatCount: req?.repeat_count ?? undefined, escalated: req?.status === "escalated" || data.card.kind === "director_report",
    assigned: true, assignee: data.card.assignee ? {
      id: data.card.assignee.id, name: data.card.assignee.display_name, role: data.card.assignee.role,
    } : undefined,
    parentConfirmedAt: req?.parent_confirmed_at ?? undefined, slots, directorNote: data.director_instruction?.text, history,
    closed: isCardReplyDone(data.card),
  };
};

export const useCards = (filter: InboxFilter, type: TypeFilter = "all", queue?: InboxQueue) => {
  const role = useSession().user?.role;
  const teacher = role === "teacher";
  return useQuery({
    queryKey: ["cards", "list", filter, type, role, queue],
    queryFn: async (): Promise<CardsResult> => {
      const apiFilter = UI_TO_API_FILTER[filter];
      /* 교사는 원장 보고 카드도 읽는다. 문의·규칙 제안 분류에 맞춰 종류별 숫자를 다시 센다 */
      const result = queue ? await readInbox(queue,1,100,type === "all" || type === "rule" || teacher ? undefined : type) : await api<CardList>(`/api/v1/cards?filter=${apiFilter}&size=100${type === "all" || type === "rule" || teacher ? "" : `&request_type=${type}`}`);
      const items = [...result.items];
      for (let page = 2; items.length < result.total; page++) {
        const next = queue ? await readInbox(queue,page,100,type === "all" || type === "rule" || teacher ? undefined : type) : await api<CardList>(`/api/v1/cards?filter=${apiFilter}&size=100&page=${page}${type === "all" || type === "rule" || teacher ? "" : `&request_type=${type}`}`);
        if (!next.items.length) throw new Error("받은 글을 모두 불러오지 못했어요.");
        items.push(...next.items);
      }
      const counts = Object.fromEntries(Object.entries(result.counts).map(([key, value]) => [API_TO_UI_FILTER[key as ApiInboxFilter], value])) as Record<InboxFilter, number>;
      const typeCounts = { all: 0, complaint: 0, consultation: 0, inquiry: 0, rule: 0, ...((result as { type_counts?: Partial<Record<TypeFilter, number>> }).type_counts ?? {}) };
      if (!teacher) return { items: items.map((item) => cardFromItem(item, item.inbox_filter ? API_TO_UI_FILTER[item.inbox_filter] : filter)), counts, typeCounts, summary: result.summary };
      // 같은 목록에 답장 등 다른 카드가 없는 요청만 원장 보고로 보여 중복을 막는다.
      const teacherItems = (items: CardItem[]) => items.filter((item) => item.kind !== "director_report" || !item.request_id || !items.some((other) => other.kind !== "director_report" && other.request_id === item.request_id));
      const own = teacherItems(items);
      /* 규칙 제안 카드는 학부모 문의가 아니라서 문의·상담·민원 숫자에 넣지 않고 따로 센다 */
      const isRule = (item: CardItem) => item.kind === "rule_proposal";
      /* 화면은 민원·상담이 아닌 요청을 모두 문의로 보여 주므로(requestType) 숫자도 같은 기준으로 센다 */
      const typeOf = (item: CardItem) => requestType(item.request_type);
      const byType = (t: Exclude<TypeFilter, "all" | "rule">) => own.filter((item) => !isRule(item) && typeOf(item) === t).length;
      const recount = { all: own.length, complaint: byType("complaint"), consultation: byType("consultation"), inquiry: byType("inquiry"), rule: own.filter(isRule).length };
      const shown = type === "all" ? own : type === "rule" ? own.filter(isRule) : own.filter((item) => !isRule(item) && typeOf(item) === type);
      /* 다른 상태도 표시한 카드 수로 센다 */
      const others = await Promise.all(
        ALL_FILTERS.filter((f) => f !== filter).map((f) =>
          api<CardList>(`/api/v1/cards?filter=${UI_TO_API_FILTER[f]}&size=100`)
            .then((r) => [f, teacherItems(r.items).length] as const)
            .catch(() => [f, counts[f]] as const),
        ),
      );
      return { items: shown.map((item) => cardFromItem(item, filter)), counts: { ...counts, ...Object.fromEntries(others), [filter]: own.length } as Record<InboxFilter, number>, typeCounts: recount };
    },
  });
};

/** 모든 상태의 카드를 한 줄로 합친다 (알림의 요청 ID로 카드를 찾을 때 쓴다). 상태별 목록 캐시를 그대로 같이 쓴다. */
const ALL_FILTERS: InboxFilter[] = ["review", "judge", "unassigned", "hold", "progress", "done"];
export const useAllCards = () => {
  const results = useQueries({
    queries: ALL_FILTERS.map((filter) => ({
      queryKey: ["cards", "list", filter, "flat"],
      queryFn: async () => (await api<CardList>(`/api/v1/cards?filter=${UI_TO_API_FILTER[filter]}&size=100`)).items.map((item) => cardFromItem(item, filter)),
    })),
  });
  return results.flatMap((r) => r.data ?? []);
};

export const useCard = (id: string | undefined) => {
  useLiveStream(id ? `/api/v1/cards/${id}/stream` : undefined, ["cards", "detail", id]);
  return useQuery({
    queryKey: ["cards", "detail", id],
    queryFn: () => api<CardDetail>(`/api/v1/cards/${id}`).then(cardFromDetail),
    enabled: !!id,
    refetchOnMount: ({ state: { data } }) =>
      data?.kind === "consult_slots" && data.hasDispatch && data.risk === "judge" ? "always" : true,
  });
};
/** 검사 결과 issues는 서버에서 [{field, problem}]로 온다 (field: 출처·날짜·대상·누락·민감정보). 옛 모양(문자열·message·text)도 읽는다. */
function issueText(i: unknown): string {
  if (typeof i === "string") return i;
  const o = (i ?? {}) as { field?: string; problem?: string; message?: string; text?: string };
  const t = o.problem ?? o.message ?? o.text ?? "";
  return t && o.field ? `${o.field}: ${t}` : t;
}

type ActionResponse = { card?: { id?: string; status?: string; version?: number } };

/** 카드 행동을 API 계약의 기능별 엔드포인트와 요청 본문으로 변환한다. */
/** 원장이 카드 담당 교사를 바꾼다(API 19, 문서 3.16). version은 받지 않는다 */
export function useReassign(cardId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { assigneeId: string; reason: string }) => api(`/api/v1/cards/${cardId}/reassign`, { method: "POST", body: JSON.stringify({ assignee_id: v.assigneeId, reason: v.reason }) }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["cards"] });
      qc.invalidateQueries({ queryKey: ["overview"] });
    },
  });
}

export function useCardAction(id: string, _role: Role) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ body, card }: { body: CardAction; card: Card; key: string }) => {
      const version = card.version ?? 1;
      if (body.action === "reclassify") return api<ActionResponse>(`/api/v1/cards/${id}/reclassify`, { method: "POST", body: JSON.stringify({ version, risk_level: body.risk, risk_category: body.risk === "urgent" ? body.riskCategory : null, reason: body.reason }) });
      if (body.action === "confirm_slot") return api<ActionResponse>(`/api/v1/cards/${id}/bookings`, { method: "POST", body: JSON.stringify({ version, slot_id: Number(body.slotId) }) });
      if (body.action === "note") return api<ActionResponse>(`/api/v1/cards/${id}/instructions`, { method: "POST", body: JSON.stringify({ version, instruction: body.text }) });
      const hasDraft = body.action === "approve_send" && (body.draft !== undefined || body.evidenceChunkIds !== undefined);
      const decision = body.action === "approve_send" ? (hasDraft ? "edit_approve" : "approve") : body.action === "reject" ? "dismiss" : body.action === "reject_time" ? "reject" : body.action;
      const payload: Record<string, unknown> = { version, decision };
      if (body.action === "approve_send" && hasDraft) {
        const edited: Record<string, unknown> = { text: body.draft ?? card.draft ?? "" };
        if (body.evidenceChunkIds !== undefined) edited.evidence_chunk_ids = body.evidenceChunkIds;
        payload.edited_content = edited;
      }
      if (body.action === "reject" || body.action === "reject_time") Object.assign(payload, { reason_code: body.reasonCode, reason_text: body.reason });
      if (body.action === "hold") Object.assign(payload, { reason_text: body.reason, hold_until: body.until });
      if (body.action === "escalate" && body.reason) payload.reason_text = body.reason;
      if (body.action === "complete" && body.reason) payload.reason_text = body.reason;
      return api<ActionResponse>(`/api/v1/cards/${id}/decisions`, { method: "POST", body: JSON.stringify(payload) });
    },
    onSuccess: async () => {
      await Promise.all(["cards", "overview", "v2-inbox", "v2-sum-cards", "v2-home-cards", "notes"].map(key => qc.invalidateQueries({ queryKey: [key] })));
    },
  });
}

export const newKey = () => uuid();

/** 화면을 열어 둔 사이 원장이 말을 남겨 막힌 것이면 서버가 준 안내. 그냥 '바뀌었어요'라고 하면 그 말을 못 보고 답을 보낸다 */
export const directorSpoke = (e: unknown) => {
  const { details, message } = (e ?? {}) as { details?: { director_instruction?: boolean }; message?: string };
  return details?.director_instruction ? message : undefined;
};
