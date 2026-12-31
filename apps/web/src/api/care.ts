import { dayKST } from "@/domain/datetime";
import { isOpenCare } from "@/domain/status";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { RequestIntent } from "@/domain/status";
import type { PickupCheckMethod, PickupCheckRecord } from "@/features/care/pickupCheck";
import type { PickupMethod } from "./requests";
import { api } from "./client";

/**
 * 투약·귀가 요청 (API 35·36, 문서 3.27).
 * 목록에는 아이 이름이 없어 요청 문장(title)으로 보여 준다. 이름이 내려오면 이 타입에 칸만 더하면 된다.
 */
export type CareType = "medication" | "pickup";
export type CareStatus = "received" | "assigned" | "completed" | "rejected";
export type PickupNotice = { state: "pending" | "different" | "unclear"; person: string | null; submitted_relation: string | null };
export type CareItem = {
  id: string;
  type: CareType;
  title: string;
  status: CareStatus;
  sort_minute?: number | null;
  status_label: string;
  resolution?: "cancelled" | "rejected";
  updated_at: string;
  next_action: "confirm" | "complete" | null;
  version: number;
  unregistered_pickup: boolean;
  pickup_recheck?: boolean;
  missing_fields: string[];
  /** 완료 때 남긴 처리 결과 한 줄. 그날 알림장 입력의 이 요청 자리에 들어간다 */
  result_line?: string | null;
  /** 투약·귀가는 늘 ask(부탁) */
  intent?: RequestIntent | null;
  /** 접수 시각. 목록 응답에는 아직 없어서 없으면 updated_at 날짜로 대신 센다 */
  created_at?: string;
  /** 태웅님이 11/24에 추가하기로 한 칸. 서버에 올라오기 전에는 없다 */
  child_id?: string;
  child_name?: string;
  /** 투약 시간 HH:MM (#439). 귀가·시간 없는 투약은 null */
  medication_time?: string | null;
  /** 희망 귀가 시각 HH:MM (#450). 보호자가 적은 값 그대로, 없으면 null */
  pickup_time?: string | null;
  /** 완료 시각(API CareRequestItem.completed_at) */
  completed_at?: string | null;
  /** 선생님이 직접 적은 실제 투약 시각(HH:MM). 적지 않았으면 null */
  actual_time?: string | null;
  actual_at?: string | null;
  /** 투약·하원을 할 날 YYYY-MM-DD(KST). 오늘 케어는 이 날짜로 거른다 */
  care_date?: string;
  /** 分리한 부탁의 날짜를 못 정했어요. 확인·완료 전에 보호자가 날짜를 정해요 */
  date_unclear?: boolean;
  /** 선생님이 확인할 것: date(날짜를 못 정해 보낸 날에 둠) · sibling(형제 글에서 함께 만든 칸) · other_child(다른 집 아이 이름이 같이 적힘) · medications(글에 약이 둘 이상) · one_of_meds(글의 다른 약은 따로 요청이 있음) */
  care_checks?: ("date" | "sibling" | "other_child" | "medications" | "one_of_meds" | "pickup_method" | "pickup_person")[];
  pickup_method?: PickupMethod | null;
  bus_assigned?: boolean | null;
  bus_unconfirmed?: boolean;
  bus_route_name?: string | null;
  bus_stop_name?: string | null;
  pickup_notice?: PickupNotice | null;
  pickup_name?: string | null;
  pickup_relation?: string | null;
  medication_name?: string | null;
  medication_dose?: string | null;
  /** 보호자가 접수 뒤 고친 칸 이름 */
  changed_fields?: string[];
  /** 보호자가 칸을 고친 때와 고친 칸, 오래된 것부터 */
  field_edits?: { at: string; fields: string[] }[];
  /** 접수 뒤 이어 쓴 마지막 글. differs: AI가 칸과 어긋난다고 읽었는지(null이면 아직 못 읽음). edited_after: 이 글 뒤에 고친 칸 */
  last_word?: { message_id: number; body: string; sent_at: string; differs: boolean | null; edited_after: string[] } | null;
  /** 등록 안 된 분 하원에서 교직원이 직접 확인한 기록(확인·인계 순서, 현재 판 기준) */
  pickup_checks?: PickupCheckRecord[];
};

/** 칸보다 먼저 보여 줄 마지막 글. AI가 칸과 어긋나지 않는다고 읽은 글만 뒤로 둔다. 못 읽었으면 먼저 보인다 */
export const careSaid = (c: CareItem) => (c.last_word && c.last_word.differs !== false ? c.last_word : null);
export const SAID_LABEL = "보호자가 마지막에 보낸 글";
/** 마지막 글을 먼저 보일 때 칸 값 앞에 붙이는 말. 글 뒤에 칸을 고쳤으면 '그 전'이 아니다 */
export const careWas = (c: CareItem) => (c.last_word?.edited_after.length ? "지금 칸에 적힌 내용" : "그 전에 고른 내용");
/** 목록에서는 앞부분만. 전체는 눌러서 본다 */
export const careSaidShort = (body: string) => { const t = body.replace(/\s+/g, " ").trim(); return t.length > 90 ? `“${t.slice(0, 90)}…”` : `“${t}”`; };

/** 이 요청을 할 날. 서버가 care_date를 주기 전 판은 접수 날로 센다 */
export const careDay = (c: Pick<CareItem, "care_date" | "created_at" | "updated_at" | "date_unclear">) => c.date_unclear ? "" : c.care_date ?? dayKST(c.created_at ?? c.updated_at);
/** 아직 안 끝난 요청을 할 날로 나눈다. 지난 요청이 오늘 할 일에 섞이면 오늘 인계했다고 보호자께 알림이 간다(12/30) */
export const careByDay = (items: CareItem[], today: string) => {
  const pending = items.filter((c) => isOpenCare(c.status));
  const open = pending.filter((c) => !c.date_unclear);
  return { now: open.filter((c) => careDay(c) === today), past: open.filter((c) => careDay(c) < today), next: open.filter((c) => careDay(c) > today), unknown: pending.filter((c) => c.date_unclear) };
};
/** 오늘 할 요청 가운데 선생님이 아직 확인하지 않은 것 */
export const careToCheck = (c: CareItem, today: string) => c.status === "received" && careDay(c) === today;
export const CHECK_LABEL: Record<string, string> = { date: "날짜를 못 정해 보낸 날에 뒀어요. 보호자 글을 보고 날짜를 확인해 주세요.", sibling: "형제 요청 글에 함께 적혀 이 아이 칸에도 올렸어요. 맞는지 확인해 주세요.", other_child: "다른 집 아이 이름이 함께 적혀 있어요. 그 아이 칸에는 올리지 않았으니 확인해 주세요.", medications: "글에 약이 둘 이상 적혀 있어요. 위 칸만 보지 말고 보호자 글을 보고 모두 확인해 주세요.", pickup_method: "글에서 읽은 하원 방법과 오는 분 칸이 다를 수 있어요. 보호자에게 하원 방법과 오는 분을 확인해 주세요.", one_of_meds: "보호자가 약을 여러 개 부탁해서 약마다 따로 올라와 있어요. 여기서는 위 칸의 약만 먹여 주세요." };

export const MISSING_LABEL: Record<string, string> = { medication_name: "약 이름", medication_dose: "용량", medication_time: "먹일 시간" };

/** all: 원장처럼 반을 정하지 않고 원 전체를 볼 때 */
export function useCareRequests(classroomId?: string, all = false, refresh = false) {
  return useQuery({
    queryKey: ["care-requests", classroomId],
    queryFn: async () => {
      const path = `/api/v1/care-requests?size=100&sort=-created_at${classroomId ? `&classroom_id=${classroomId}` : ""}`;
      const first = await api<{ items: CareItem[]; total: number }>(`${path}&page=1`);
      const items = [...first.items];
      for (let page = 2; items.length < first.total; page++) {
        const next = await api<{ items: CareItem[]; total: number }>(`${path}&page=${page}`);
        if (!next.items.length) throw new Error("투약·하원 요청 목록을 모두 불러오지 못했어요.");
        items.push(...next.items);
      }
      return [...new Map(items.map((item) => [item.id, item])).values()];
    },
    enabled: all || !!classroomId,
    refetchInterval: refresh ? 15_000 : false,
  });
}

/** confirm = 내용을 확인했다, complete = 실제로 투약·인계를 마쳤다 */
export function useCareDecision() {
  const qc = useQueryClient();
  return useMutation({
    /* reject는 사유(reason_text 1~1000자)가 필요하고, 사유는 보호자에게 전달된다 */
    /* result_line·actual_time은 완료 때만 보내는 선택 칸. 비우면 서버가 시각 없는 종류별 기본 문장을 만든다 */
    mutationFn: async (v: { id: string; decision: "confirm" | "complete" | "reject" | "undo"; version: number; reason_text?: string; result_line?: string; actual_time?: string; actual_date?: string; pickup_check?: PickupCheckMethod; bus_check?: boolean; type?: CareType }) => {
      /* 등록된 인계자로 접수된 귀가 요청은 confirm·complete에 같은 pickup_guardian_id를 다시 보낸다(문서 3.27). 미등록이면 생략한다 */
      let guardian: string | undefined;
      if (v.type === "pickup" && v.decision !== "reject" && v.decision !== "undo") {
        const d = await api<{ care?: { pickup_guardian_id?: string | null } | null }>(`/api/v1/requests/${v.id}`).catch(() => null);
        guardian = d?.care?.pickup_guardian_id ?? undefined;
      }
      return api(`/api/v1/requests/${v.id}/care-decisions`, { method: "POST", body: JSON.stringify({ decision: v.decision, version: v.version, ...(guardian ? { pickup_guardian_id: guardian } : {}), ...(v.pickup_check ? { pickup_check: v.pickup_check } : {}), ...(v.bus_check ? { bus_check: true } : {}), ...(v.reason_text ? { reason_text: v.reason_text } : {}), ...(v.decision === "complete" && v.actual_time?.trim() ? { actual_time: v.actual_time.trim(), actual_date: v.actual_date } : {}), ...(v.decision === "complete" && v.result_line?.trim() ? { result_line: v.result_line.trim() } : {}) }) });
    },
    /* 알림장의 투약·하원 줄과 홈 탭의 검토 배지도 같은 요청의 상태를 보여 준다 */
    onSettled: () => { void qc.invalidateQueries({ queryKey: ["notes"] }); void qc.invalidateQueries({ queryKey: ["staff", "reviews"] }); return qc.invalidateQueries({ queryKey: ["care-requests"] }); },
  });
}
