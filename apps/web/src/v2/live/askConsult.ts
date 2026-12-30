import { api } from "@/api/client";
import type { StaffRequest, WaitingState } from "@/api/requests";
import type { StaffReview } from "@/api/reviews";
import { togetherLine } from "./cardState";

export type ConsultCard = {
  id: string;
  kind: string;
  request_id?: string | null;
  request_type?: string | null;
  child_name?: string | null;
  title: string;
  is_urgent?: boolean;
};

export type ConsultRow = {
  id: string;
  child: string;
  title: string;
  line: string;
  to: string;
  consultSlots?: boolean;
  track?: "card" | "followup" | "consult_wait";
  waitingState?: WaitingState;
  waitingCardId?: string | null;
};
export type ConsultResult = {
  key: string;
  say: string;
  title?: string;
  head?: boolean;
  go?: string;
  to: string;
  rows?: ConsultRow[];
};

const isConsult = (c: ConsultCard) =>
  c.kind === "consult_slots" || c.kind === "consult_summary" || c.request_type === "consultation" || c.request_type === "consult";

const who = (c: Pick<ConsultCard, "child_name">) => c.child_name || "반 전체";

const holdDay = (iso?: string | null) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso ?? "");
  return m ? `${Number(m[2])}월 ${Number(m[3])}일` : "";
};

const WAIT_LINE: Record<WaitingState, (r: StaffRequest) => string> = {
  choosing_slots: () => "보호자가 시간을 고르는 중",
  waiting_parent: () => "보호자 답을 기다리는 중",
  director_review: () => "원장님이 확인하는 중",
  on_hold: (r) => { const d = holdDay(r.hold_until); return d ? `${d}까지 보류` : "보류해 둔 상담"; },
  assigning: () => "담당 선생님을 정하는 중",
  preparing_slots: () => "시간 후보를 고르는 중",
  other_teacher: () => "다른 선생님이 확인하는 중",
};

const WAIT_ONE: Record<WaitingState, (r: StaffRequest) => string> = {
  choosing_slots: (r) => (r.child_name ? `${r.child_name} 보호자가 시간을 고르는 중이에요.` : "보호자가 시간을 고르는 중인 상담이 있어요."),
  waiting_parent: (r) => (r.child_name ? `${r.child_name} 보호자 답을 기다리는 중이에요.` : "보호자 답을 기다리는 중인 상담이 있어요."),
  director_review: (r) => (r.child_name ? `${r.child_name} 상담은 원장님이 확인하는 중이에요.` : "원장님이 확인하는 중인 상담이 있어요."),
  on_hold: (r) => {
    const d = holdDay(r.hold_until);
    return r.child_name
      ? `${r.child_name} 상담은 ${d ? `${d}까지 ` : ""}보류해 두었어요.`
      : d ? `${d}까지 보류해 둔 상담이 있어요.` : "보류해 둔 상담이 있어요.";
  },
  assigning: (r) => (r.child_name ? `${r.child_name} 상담은 담당 선생님을 정하는 중이에요.` : "담당 선생님을 정하는 중인 상담이 있어요."),
  preparing_slots: (r) => (r.child_name ? `${r.child_name} 상담은 시간 후보를 고르는 중이에요.` : "시간 후보를 고르는 중인 상담이 있어요."),
  other_teacher: (r) => (r.child_name ? `${r.child_name} 상담은 다른 선생님이 확인하는 중이에요.` : "다른 선생님이 확인하는 중인 상담이 있어요."),
};

const WAIT_MANY: Record<WaitingState, (n: number, also: boolean) => string> = {
  choosing_slots: (n, also) => `보호자가 시간을 고르는 중인 상담${also ? "도" : "이"} ${n}건 있어요.`,
  waiting_parent: (n, also) => `보호자 답을 기다리는 중인 상담${also ? "도" : "이"} ${n}건 있어요.`,
  director_review: (n, also) => `원장님이 확인하는 중인 상담${also ? "도" : "이"} ${n}건 있어요.`,
  on_hold: (n, also) => `보류해 둔 상담${also ? "도" : "이"} ${n}건 있어요.`,
  assigning: (n, also) => `담당 선생님을 정하는 중인 상담${also ? "도" : "이"} ${n}건 있어요.`,
  preparing_slots: (n, also) => `시간 후보를 고르는 중인 상담${also ? "도" : "이"} ${n}건 있어요.`,
  other_teacher: (n, also) => `다른 선생님이 확인하는 중인 상담${also ? "도" : "이"} ${n}건 있어요.`,
};

async function loadPages<T extends { id: string }>(path: string, errorMessage: string): Promise<T[]> {
  const first = await api<{ items: T[]; total: number }>(`${path}&page=1`);
  const byId = new Map<string, T>();
  for (const item of first.items) byId.set(item.id, item);
  let loaded = first.items.length;
  for (let page = 2; loaded < first.total; page++) {
    const next = await api<{ items: T[]; total: number }>(`${path}&page=${page}`);
    if (!next.items.length) throw new Error(errorMessage);
    loaded += next.items.length;
    for (const item of next.items) byId.set(item.id, item);
  }
  return [...byId.values()];
}

/** 확인할 글과 판단 필요(uncertain) 글을 함께 읽어 온다. 판단 필요 상담도 담임이 시간을 바로 확정할 수 있다 */
export async function loadAskCards(): Promise<ConsultCard[]> {
  const [review, uncertain] = await Promise.all([
    loadPages<ConsultCard>("/api/v1/cards?filter=needs_review&size=100", "받은 글을 모두 불러오지 못했어요."),
    loadPages<ConsultCard>("/api/v1/cards?filter=uncertain&size=100", "받은 글을 모두 불러오지 못했어요."),
  ]);
  const byId = new Map<string, ConsultCard>();
  for (const card of [...review, ...uncertain]) byId.set(card.id, card);
  return [...byId.values()];
}

/** 기다리는 중인 교직원 상담 요청 목록을 모두 불러온다. 서버가 현재 반·담당 권한에 맞는 요청만 내려준다 */
export async function loadConsultRequests(): Promise<StaffRequest[]> {
  return loadPages<StaffRequest>(
    "/api/v1/requests?type=consultation&waiting_only=true&size=100&sort=-updated_at",
    "상담 요청을 모두 불러오지 못했어요.",
  );
}

function waitingTo(r: StaffRequest): string {
  /* 다른 담당자에게 넘어간 awaiting_review 상담은 받은함 글에서 담당 변경 사유를 그대로 보인다 */
  if (r.status === "awaiting_review" && r.waiting_card_id) return `/teacher/inbox/${r.waiting_card_id}`;
  return `/teacher/consults/${r.id}`;
}

export function consultResults(
  cards: ConsultCard[] | undefined,
  mixed: { mixed: StaffReview[]; cardOf: (r: StaffReview) => { id: string; request_type?: string | null } | undefined },
  consults: StaffRequest[] | undefined,
): ConsultResult[] {
  const waiting = (consults ?? []).filter((r): r is StaffRequest & { waiting_state: WaitingState } => !!r.waiting_state);
  const waitingIds = new Set(waiting.map((r) => r.id));

  /* 원장 보고 카드와 서버가 대기 중으로 분류한 상담은 선생님의 '지금 확인할 것'에 섞지 않는다 */
  const asks = mixed.mixed.filter((r) => r.target.work_type === "consultation");
  const items: ConsultRow[] = [
    ...(cards ?? [])
      .filter((c) => isConsult(c) && c.kind !== "director_report" && (!c.request_id || !waitingIds.has(c.request_id)))
      .map((c) => ({
        id: c.id,
        child: c.child_name ?? "",
        title: `${who(c)} 상담`,
        to: `/teacher/inbox/${c.id}`,
        consultSlots: c.kind === "consult_slots",
        track: c.kind === "consult_slots" ? undefined : ("card" as const),
        line: c.kind === "consult_summary" ? "최근 관찰기록 정리 완료" : c.kind === "consult_slots" ? "보호자가 고른 시간을 확정해 주세요" : "확인할 글이 있어요",
      })),
    ...asks.map((r) => {
      const c = mixed.cardOf(r), said = r.request_preview, line = togetherLine(c?.request_type, r.target.work_type);
      return {
        id: r.id,
        child: r.child_name ?? "",
        title: said ? `“${said}${said.length >= 40 ? "…" : ""}”` : `${r.child_name || "보호자"} 상담`,
        line,
        to: c ? `/teacher/inbox/${c.id}` : `/teacher/home?review=${r.id}`,
        track: "followup" as const,
      };
    }),
  ];

  const n = items.length;
  const w = waiting.length;
  if (!n && !w) return [{ key: "consult", say: "지금 확인할 상담 요청은 없어요.", go: "상담 열기", to: "/teacher/consults" }];

  const out: ConsultResult[] = [];
  if (n) {
    const child = items.every((x) => x.child && x.child === items[0].child) ? items[0].child : "";
    const what = asks.length === n ? "상담 부탁이 있어요." : "상담으로 확인할 일이 있어요.";
    const say = `${child ? `${child} 보호자 글` : "보호자 글"}${n > 1 ? ` ${n}건` : ""}에 ${what}${n > 1 ? " 어떤 글부터 볼까요?" : ""}`;
    const rows = items.slice(0, 3).map((x) => (child || !x.child || x.title.startsWith(x.child) ? x : { ...x, line: `${x.child} 보호자 · ${x.line}` }));
    out.push({ key: "consult", say, title: "상담", rows, go: n > 3 ? "받은함에서 더 보기" : undefined, to: "/teacher/inbox" });
  }
  if (w) {
    const same = waiting.every((r) => r.waiting_state === waiting[0].waiting_state);
    const detail = w === 1
      ? WAIT_ONE[waiting[0].waiting_state](waiting[0])
      : same
        ? WAIT_MANY[waiting[0].waiting_state](w, n > 0)
        : `기다리는 중인 상담${n > 0 ? "도" : "이"} ${w}건 있어요.`;
    const say = n ? (w === 1 ? `기다리는 중인 상담도 있어요. ${detail}` : detail) : `지금 확인할 상담 요청은 없어요. ${detail}`;
    const rows: ConsultRow[] = waiting.slice(0, 3).map((r) => ({
      id: r.id,
      child: r.child_name ?? "",
      title: r.child_name ? `${r.child_name} 상담` : r.title || "상담",
      line: WAIT_LINE[r.waiting_state](r),
      to: waitingTo(r),
      track: "consult_wait" as const,
      waitingState: r.waiting_state,
      waitingCardId: r.waiting_card_id ?? null,
    }));
    out.push({
      key: "consult-wait",
      say,
      title: "기다리는 중인 상담",
      head: true,
      rows,
      go: w > 3 ? "상담에서 더 보기" : "상담 열기",
      to: "/teacher/consults",
    });
  }
  return out;
}
