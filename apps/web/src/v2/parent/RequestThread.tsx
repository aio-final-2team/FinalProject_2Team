import { isReading, RequestReading } from "@/v2/parent/RequestReading";
import { actualTimeLabel } from "@/features/care/actualTime";
import { isCancelled, progressTimes } from "@/domain/status";
import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { confirmedLine } from "@/v2/parent/consultTime";
import { slotLabel, TYPE_LABEL, useCancelRequest, useConfirmRequest, usePatchCare, usePostMessage, useRequest, type Cancellation, type LinkedRequest, type RequestDetail, reqTitle } from "@/api/requests";
import { toHHMM } from "@/v2/live/careClock";
import { ApiError } from "@/api/client";
import { RELATION_LABEL } from "@/api/account";
import { carePatch, careSaved, type CareKey } from "@/features/parent/careEdit";
import { ClosedNote, DayInput, useClosedName } from "@/v2/parent/careDays";
import { dayName } from "@/v2/parent/BuddyFound";
import { kstDate } from "@/api/staff";
import { ConsultSlots } from "@/features/parent/ConsultSlots";
import { PrimaryButton } from "@/components/Dock";
import { Icon } from "@/components/Icon";
import { BuddyLine, BuddyThinking, Decide, Mine, Quick, RequestsTabLink, type QuickTone } from "@/features/parent/chat";
import { statusTone } from "@/features/parent/parts";
import { ScreenTop } from "@/components/ScreenTop";
import { QueryState } from "@/components/QueryState";
import { MemoryCandidates } from "@/features/parent/MemoryCandidates";
import { ro, term } from "@/domain/wording";

const STEPS = ["접수", "선생님 확인", "답변", "완료"];
/** 유형별 3번째 단계 이름: 상담은 예약, 투약·귀가는 처리, 문의·민원은 답변 */
const THIRD: Record<string, string> = { consultation: "예약", medication: "처리", pickup: "처리" };
/** 요청 상태 → 진행 단계 (디자인 시스템 7.12 가로 점 단계). escalated면 2단계 이름이 '원장님 확인' */
const STEP_OF: Record<string, number> = { received: 0, classified: 0, needs_info: 1, assigned: 1, awaiting_review: 1, escalated: 1, on_hold: 1, approved: 1, sent_or_booked: 2, completed: 3, rejected: 3 };

/* 등록 보호자를 고르면 서버가 관계를 코드로 준다(mother·father·grandparent·other). 직접 적은 관계는 그대로 */
const RELATION: Record<string, string> = RELATION_LABEL;
const hm = (iso: string) => new Intl.DateTimeFormat("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(iso));

/** 투약·귀가에서 대화로 고칠 수 있는 칸과 버디가 묻는 말. 날짜는 글로 받지 않고 눌러서 고른다 */
type Field = { key: CareKey; label: string; q: string; placeholder: string };
const DAY: Field = { key: "care_date", label: "날짜", q: "언제로 바꿀까요?", placeholder: "" };
const CARE_FIELDS: Record<"medication" | "pickup", Field[]> = {
  medication: [
    { key: "medication_name", label: "약", q: "어떤 약으로 바꿀까요?", placeholder: "예: 해열 시럽" },
    { key: "medication_time", label: "먹일 때", q: "하루 중 언제 먹이면 될까요?", placeholder: "예: 점심 먹고, 12:30" },
    { key: "medication_dose", label: "먹일 양", q: "얼마나 먹이면 될까요? 약 봉투에 적힌 대로 적어 주세요.", placeholder: "예: 2.5ml" },
  ],
  pickup: [
    { key: "pickup_name", label: "오는 분", q: "누가 데리러 오나요?", placeholder: "예: 김미영" },
    { key: "pickup_relation", label: "관계", q: "아이와 어떤 관계인가요?", placeholder: "예: 이모" },
    { key: "pickup_time", label: "오는 시간", q: "몇 시쯤 오시나요?", placeholder: "예: 16:30" },
  ],
};
/** 투약·하원을 할 날(서버 care_date, YYYY-MM-DD) */
const careDay = (d: string) => new Date(`${d}T12:00:00+09:00`).toLocaleDateString("ko-KR", { timeZone: "Asia/Seoul", month: "long", day: "numeric", weekday: "short" });
const careValue = (care: NonNullable<RequestDetail["care"]>, key: CareKey) => key === "care_date" ? care.care_date && careDay(care.care_date) :
  key === "pickup_relation" ? RELATION[care.pickup_relation ?? ""] ?? care.pickup_relation : key === "pickup_time" ? care.pickup_time?.slice(0, 5) : (care as unknown as Record<string, string | null | undefined>)[key];

/** P-04 요청 상세(요청 탭에서 열 때): 위에 상태바, 아래는 그 요청의 대화 */
/** 앞 글과 다음 글 사이에 있었던 취소. 앞 글이 없으면 처음부터, 다음 글이 없으면 끝까지 */
const cancelsBetween = (items: Cancellation[], from?: string, to?: string) =>
  items.filter((c) => { const at = Date.parse(c.cancelled_at); return (!from || at >= Date.parse(from)) && (!to || at < Date.parse(to)); });

/** 취소·다시 잡기 한 번: 언제 하려던 상담인지, 누가 왜, 몇 시에 */
function CancelLine({ c }: { c: Cancellation }) {
  const who = c.cancelled_by === "teacher" ? "선생님이 " : "";
  return (
    <BuddyLine>
      {who}{c.rescheduled ? "상담 시간을 바꾸기로 했어요." : "상담을 취소했어요."}
      {c.reason ? <><br />“{c.reason}”</> : null}
      <span className="mt-1 block text-caption text-ink2">원래 시간 {slotLabel(c.period)}<br />{new Date(c.cancelled_at).toLocaleDateString("ko-KR", { month: "long", day: "numeric", timeZone: "Asia/Seoul" })} {hm(c.cancelled_at)}에 {c.rescheduled ? "바꿈" : "취소"}</span>
    </BuddyLine>
  );
}

/** 이 글에서 따로 접수한 부탁·질문(서버가 나눈 것). 보호자가 접수된 줄 모르지 않게 그 글 바로 아래에 알린다 */
function SplitLine({ x }: { x: LinkedRequest }) {
  const label = TYPE_LABEL[x.type] ?? "요청";
  const care = x.type === "medication" || x.type === "pickup";
  return (
    <BuddyLine>
      {care ? `글에 있는 ${label} 부탁은 ${x.care_date ? `${careDay(x.care_date)} 하루로 ` : ""}따로 접수했어요.` : `글에 있는 ${x.type === "inquiry" ? "질문은" : `${label} 이야기는`} ${label}${ro(label)} 따로 접수했어요.`}
      {" "}<Link to={`/parent/requests/${x.id}`} className="font-semibold text-accent-ink underline underline-offset-2">{label} 요청 보기</Link>
    </BuddyLine>
  );
}
/** 여러 날 부탁의 다른 날. 누르면 그날 요청으로 간다 */
const Days = ({ items }: { items: LinkedRequest[] }) => <>{items.map((x, i) => <Fragment key={x.id}>{i ? ", " : ""}<Link to={`/parent/requests/${x.id}`} className="font-semibold text-accent-ink underline underline-offset-2">{x.care_date ? careDay(x.care_date) : "다른 날"}</Link></Fragment>)}</>;

type Entry = { who: "me" | "buddy"; text: ReactNode; error?: boolean };

/**
 * 요청 하나의 대화. 요청 탭 상세와 유치온 친구 대화가 같이 쓴다(12/03 종류별 대화 정리 1A~5A).
 * - 진행은 "○○으로 선생님께 전했어요" 버디 말풍선(단계 막대 + 지금 상태)이 알려 준다. 투약·귀가는 그 안에 보낸 내용 요약.
 * - 투약·귀가 고치기·취소, 민원 확인했어요, 상담 시간 고르기는 대화 속 칩으로 한다(양식 카드·시트·토스트 없음).
 * - 서버는 이런 안내 말을 대화에 넣지 않는다(서버 말 = 보호자·선생님 글, AI 범위 밖 안내). 버디 말은 상태를 보고 정한 문구다.
 * inline: '묻고 전하기' 대화의 한 칸으로 그릴 때. 말하는 칸은 그 화면에 하나뿐이라, 여기 입력창은 약·시간을 고치는 동안(active)만 나온다. said는 이미 대화에 보인 내 말(두 번 그리지 않는다).
 * embedded: 유치온 친구 안에서 보낸 직후 이어 붙일 때(머리 제목·상태바 없음, 아래에 '다른 내용 새로 말하기').
 */
export function RequestThread({ requestId, embedded, inline, onNew, back, top, initialAction }: { requestId?: string; embedded?: boolean; inline?: { said: string[]; active: boolean; onEdit: (on: boolean) => void; onMore: () => void }; onNew?: () => void; back?: { to: string; label: string }; top?: ReactNode; initialAction?: "edit" | "cancel" | "reply" }) {
  const q = useRequest(requestId, true);
  const confirm = useConfirmRequest(requestId ?? "");
  const post = usePostMessage(requestId ?? "");
  const cancel = useCancelRequest(requestId ?? "");
  const patch = usePatchCare(requestId ?? "");
  const [text, setText] = useState("");
  const box = useRef<HTMLTextAreaElement>(null);
  /* 이번 화면에서 주고받은 말(고치기·취소 대화, 실패 안내). 새로고침하면 서버 상태로 다시 그린다 */
  const [log, setLog] = useState<Entry[]>([]);
  const add = (...e: Entry[]) => setLog((x) => [...x, ...e]);
  const [editing, setEditing] = useState<null | "pick" | CareKey>(initialAction === "edit" ? "pick" : null);
  /* 오는 분을 바꾸는 중인 새 이름. 관계까지 들은 뒤 함께 보낸다(아직 보내지 않은 값) */
  const [newName, setNewName] = useState<string | null>(null);
  /* 고친 뒤에는 "바꿀 게 있나요?" 카드를 다시 띄우지 않고 끝난 상태를 보여 준다(12/24 QA F1). 또 고치려면 아래 한 줄로 */
  const [fixed, setFixed] = useState(false);
  const [asking, setAsking] = useState<null | "cancel">(initialAction === "cancel" ? "cancel" : null);
  /* 대화가 이어지면 새 말이 입력창 뒤에 가리지 않게 그 자리까지 내린다 */
  const [calendar, setCalendar] = useState<string | null | false>(false); /* 달력을 펴고 고른 날. 닫혀 있으면 false, 아직 안 골랐으면 null */
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { if (!inline && (log.length || initialAction)) end.current?.scrollIntoView({ block: "end", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); }, [log.length, editing, calendar, !!inline, initialAction, q.data?.request.id]);

  const d = q.data;
  const r = d?.request;
  const owner = r?.assignee_role === "director" ? "원장님" : "선생님";
  const closed = r?.status === "completed" || r?.status === "rejected";
  const isCare = r?.type === "medication" || r?.type === "pickup";
  const care = d?.care ?? null;
  const careEditable = isCare && !!care && (r?.status === "received" || r?.status === "assigned");
  useEffect(() => { if (initialAction === "reply" && r && !closed) box.current?.focus(); }, [initialAction, r?.id, closed]);
  const cancelled = isCare && isCancelled(r);
  const cancels = d?.consultation?.cancellations ?? [];
  const chosen = d?.consultation?.slots.filter((x) => x.status === "chosen_by_parent") ?? [];
  const booking = d?.consultation?.booking ?? null;
  /* AI가 요청을 정리해 담임에게 넘기기 전(received·classified). 투약·귀가는 AI를 거치지 않는다 */
  const thinking = !!r && !isCare && (r.status === "received" || r.status === "classified");
  const canConfirm = r?.type === "complaint" && r.status === "sent_or_booked" && !r.parent_confirmed_at;
  const confirmed = r?.type === "complaint" && !!r.parent_confirmed_at;
  const stepAt = progressTimes(r?.created_at, d?.timeline, r?.type === "consultation");
  /* 취소한 투약·하원은 취소하기 전 단계에서 멈춘다. 끝까지 간 것처럼 '완료'에 시각과 점을 찍지 않는다 */
  const step = !r ? 0 : cancelled ? (stepAt[1] ? 1 : 0) : STEP_OF[r.status] ?? 1;
  const label = r ? TYPE_LABEL[r.type] : ""; /* 한 대화에 요청이 여럿 이어지면 단추만 보고는 어느 요청인지 모른다 */
  const fields = r && isCare ? (r.type === "pickup" && care?.pickup_method === "bus" ? CARE_FIELDS.pickup.filter((f) => f.key === "pickup_time") : CARE_FIELDS[r.type as "medication" | "pickup"]) : [];
  const field = [DAY, ...fields].find((f) => f.key === editing);
  const editField = field && newName && field.key === "pickup_relation" ? { ...field, q: `${newName} 님은 아이와 어떤 관계인가요? 답해 주시면 함께 전할게요.` } : field;
  const pickingDay = editField?.key === "care_date";
  const closedOn = useClosedName(pickingDay);
  /* 여러 날 부탁의 다른 날. 하루를 취소하거나 고쳐도 나머지는 그대로라 남은 날을 그 자리에서 알린다 */
  const otherDays = (d?.linked ?? []).filter((x) => x.why === "day" && x.status !== "rejected");
  const otherMeds = (d?.linked ?? []).filter((x) => x.why === "med" && x.status !== "rejected"); /* 같은 날 함께 부탁한 다른 약 */
  const takenDays = [care?.care_date, ...otherDays.map((x) => x.care_date)];
  const leftDays = otherDays.filter((x) => x.status !== "completed");
  /* 묻고 전하기 안에서는 그 대화가 입력칸 높이와 지난 말을 읽는 중인지를 보고 자리를 맞춘다. */
  const onEdit = inline?.onEdit;
  const asksField = careEditable && !!editField && !pickingDay;
  useEffect(() => { onEdit?.(asksField); }, [asksField]); // eslint-disable-line react-hooks/exhaustive-deps
  const lastTeacher = d ? [...d.messages].reverse().find((m) => m.sender_type === "user" && m.sender_role && m.sender_role !== "parent")?.id : undefined;

  /* 답을 바라지 않고 알려 준 글은 선생님이 확인하면 끝난다. 답장이 온 것처럼 보이지 않게 '답변' 단계를 빼고 말한다 */
  const seenOnly = r?.type === "inquiry" && r.status === "completed" && !lastTeacher;
  const steps = STEPS.map((name, i) => ({ i, name: i === 1 ? `${r?.status === "escalated" ? "원장님" : owner} 확인` : i === 2 ? THIRD[r?.type ?? ""] ?? name : name })).filter(({ i }) => !(seenOnly && i === 2));

  const doConfirm = () => confirm.mutate(undefined, { onError: () => add({ who: "buddy", text: "확인을 보내지 못했어요. 다시 눌러 주세요.", error: true }) });
  const doCancel = () => {
    add({ who: "buddy", text: `${label} 요청을 정말 취소할까요? 선생님께 취소했다고 알려요.` }, { who: "me", text: "취소할게요" });
    setAsking(null);
    cancel.mutate(undefined, { onError: (e) => add({ who: "buddy", error: true, text: e instanceof ApiError && e.status === 409 ? "선생님이 이미 처리해서 취소할 수 없어요." : "취소하지 못했어요. 다시 눌러 주세요." }) });
  };
  const submit = () => {
    const v = text.trim();
    if (!v) return;
    if (editField && !pickingDay && care) {
      if (editField.key === "pickup_name") {
        add({ who: "buddy", text: editField.q }, { who: "me", text: v });
        setNewName(v); setEditing("pickup_relation"); setText("");
        return;
      }
      /* 서버는 오는 시간을 16:30 꼴로만 받는다. 확인 카드와 같은 읽기로 바꾸고, 다 못 읽으면 보내지 않고 알린다("5시 10분이요" → 17:10) */
      const value = editField.key === "pickup_time" ? toHHMM(v) : v;
      if (!value) return add({ who: "buddy", error: true, text: "몇 시인지 17:10처럼 적어 주세요. 날짜는 ‘그만둘래요’를 누르고 ‘날짜’에서 바꿀 수 있어요." });
      return save(editField, value, v);
    }
    post.mutate(v, { onSuccess: () => setText(""), onError: () => add({ who: "buddy", error: true, text: "보내지 못했어요. 쓴 글은 그대로 있어요. 다시 눌러 주세요." }) });
  };
  const save = (f: Field, value: string, v: string) => {
    if (!care) return;
    const sent = carePatch(care, f.key, value, newName);
    patch.mutate({ version: care.version, ...sent }, {
      onSuccess: (res) => {
        /* 보낸 값이 아니라 서버가 저장한 값으로 말한다 */
        const saved = res?.care;
        const now = saved ? [DAY, ...fields].map((x) => [x.label, careValue(saved, x.key)]).filter(([, x]) => x).map(([l, x]) => `${l} ${x}`).join(", ") : "";
        add({ who: "buddy", text: f.q }, { who: "me", text: v }, careSaved(sent, saved)
          ? { who: "buddy", text: <>고쳐서 선생님께 다시 전했어요. 선생님이 다시 확인해요.<br />{now}{leftDays.length > 0 && <><br /><Days items={leftDays} /> 부탁은 그대로예요. 그날도 바꾸려면 날짜를 눌러 주세요.</>}</> }
          : { who: "buddy", error: true, text: <>고친 내용이 그대로 저장되지 않았어요. 바뀐 내용을 선생님께 글로 남겨 주세요.{now ? <><br />지금 전해진 내용: {now}</> : null}</> });
        setEditing(null); setCalendar(false); setNewName(null); setText(""); setFixed(true);
      },
      onError: (e) => add({ who: "buddy", error: true, text: e instanceof ApiError && e.status === 409 ? "방금 선생님이 상태를 바꿨어요. 최신 내용을 보고 다시 고쳐 주세요." : f.key === "care_date" ? "그날로는 바꾸지 못했어요. 오늘부터 31일 안에서 골라 주세요. 같은 부탁이 이미 있는 날은 고를 수 없어요." : "고치지 못했어요. 쓴 글은 그대로 있어요. 다시 눌러 주세요." }),
    });
  };

  /* "○○으로 선생님께 전했어요" 아래 한 줄: 지금 상태와 다음 일. 보호자 차례·끝은 뒤에 따로 말하므로 비운다 */
  const now = !r ? "" : r.status === "on_hold" && r.hold_until ? `${careDay(r.hold_until.slice(0, 10))}에 다시 확인할 예정이에요.` : closed || canConfirm || r.status === "needs_info" ? ""
    : r.status === "escalated" ? "원장님도 함께 보고 있어요. 답이 오면 알려 드릴게요."
    : step >= 2 ? "" /* 12/24: 바로 아래 선생님 말풍선과 겹쳐 뺌 */
    : isCare ? (r.status === "assigned" ? `선생님이 확인했어요. ${r.type === "medication" ? "투약" : "인계"}하면 알려 드릴게요.` : `선생님이 확인하면 알림으로 알려 드릴게요.${care?.pickup_method === "bus" ? (care.bus_assigned === false ? " 하원 통학버스 배정이 등록돼 있지 않아요. 선생님이 탑승 가능 여부와 정류장을 먼저 확인해요." : "") : care?.unregistered_pickup ? " 등록되지 않은 분이라 선생님이 한 번 더 확인해요." : ""}`)
    : chosen.length ? "선생님이 확인하고 있어요." : "";

  return (
    <div className={embedded ? "" : "mx-auto max-w-[680px] px-4 pb-[220px] lg:pb-44"}>
      {!embedded && <ScreenTop audience="parent" back={back ?? { to: "/parent/requests", label: "요청" }} title={reqTitle(r?.title) ?? "요청"} sub={r ? <>{TYPE_LABEL[r.type] ?? r.type} · <span className={`font-bold ${statusTone(r.status, r.type)}`}>{term(r.status_label)}</span></> : undefined} />}
      <QueryState queries={[q]} skeleton={3} errorTitle="이 요청을 불러오지 못했어요">
      {r && d && (
        <>
          {!embedded && <ol className={`sticky top-2 z-10 mt-4 grid ${seenOnly ? "grid-cols-3" : "grid-cols-4"} gap-1 rounded-lg bg-card p-3 shadow-card`} aria-label="진행 단계">
            {steps.map(({ name, i }) => (
              <li key={name} className="grid justify-items-center gap-1 text-center">
                <span className={`size-3.5 rounded-full border-2 ${i < step ? "border-accent bg-accent" : i === step ? (cancelled ? "border-ink2" : "border-accent shadow-[0_0_0_3px_var(--tint)]") : "border-fill2"}`} />
                <span className={`text-caption ${i === step ? "font-bold text-ink" : "text-ink2"}`}>{name}</span>
                {i <= step && (r.type === "medication" && r.status === "completed" && i === 3
                  ? (care?.actual_time && <time className="-mt-0.5 text-caption tabular-nums text-ink2">{actualTimeLabel(care)}</time>)
                  : stepAt[i] && <time className="-mt-0.5 text-caption tabular-nums text-ink2">{hm(stepAt[i]!)}</time>)}
                {cancelled && i === step && <span className="text-caption font-bold text-ink2">{stepAt[3] ? `${hm(stepAt[3])} ` : ""}취소</span>}
              </li>
            ))}
          </ol>}

          {top}
          {(!!d.memory_candidates?.length || !!d.allergy_check) && <MemoryCandidates items={d.memory_candidates ?? []} allergyCheck={d.allergy_check} onSay={(t, error) => add({ who: "buddy", text: t, error })} />}

          {/* 대화 항목은 한 목록에 나란히 둔다(버디가 연달아 말하면 마지막에만 캐릭터 — chat.tsx 규칙) */}
          <div className={`${embedded ? "mt-2.5" : "mt-4"} grid gap-2.5`} aria-live="polite">
            {d.messages.map((m, k) => {
              const mine = m.sender_role === undefined ? m.sender_type === "user" : m.sender_role === "parent";
              const firstMine = mine && d.messages.findIndex((x) => (x.sender_role === undefined ? x.sender_type === "user" : x.sender_role === "parent")) === k;
              const before = cancelsBetween(cancels, d.messages[k - 1]?.created_at, m.created_at).map((c) => <CancelLine key={c.id} c={c} />);
              if (m.sender_type === "system") return <Fragment key={m.id}>{before}<p className="text-center text-caption text-ink2 [overflow-wrap:anywhere]">{m.body}</p></Fragment>;
              return (
                <Fragment key={m.id}>
                  {before}
                  {mine ? !inline?.said.includes(m.body.trim()) && <Mine>{m.body}</Mine> : (
                    <div data-teacher={m.sender_type === "agent" ? "agent" : m.sender_role === "director" ? "director" : "teacher"} className="max-w-[86%]">
                      <span className="mb-1 block px-1 text-caption font-bold text-ink2">{m.sender_type === "agent" ? "유치온 자동 안내" : m.sender_role === "director" ? "원장님" : "선생님"}</span>
                      <p data-bubble="teacher" className="whitespace-pre-line [overflow-wrap:anywhere] rounded-2xl rounded-tl-sm border-[1.5px] border-sep bg-card px-3.5 py-2.5 text-callout leading-relaxed">
                        {m.sender_type === "agent" && <span className="mb-1 mr-1.5 inline-flex h-5 items-center rounded-sm bg-[#FFF4DB] px-1.5 align-[1px] text-caption font-bold text-[#8A5A00] dark:bg-[#3a3322] dark:text-[#f3d38c]">자동 안내</span>}
                        {m.body}
                      </p>
                      {/* 문의 답에 참고한 원 자료는 그 답 바로 아래 한 줄(12/03 3A) */}
                      {m.id === lastTeacher && !!d.sources?.length && <p className="mt-1 px-1 text-caption text-ink2">참고: {d.sources.map((s, i) => <b key={i} className="font-semibold text-ink">{i ? ", " : ""}{s.document_title}{s.location ? ` · ${s.location}` : ""}</b>)}</p>}
                    </div>
                  )}
                  {firstMine && !thinking && (
                    <BuddyLine live={!closed && step < 2 && r.status !== "needs_info" && !canConfirm && !editing && !asking}>
                      <b className="font-semibold">{d.consultation?.requested_mode ? { video: "화상 ", in_person: "대면 " }[d.consultation.requested_mode] : ""}{TYPE_LABEL[r.type]}{ro(TYPE_LABEL[r.type] ?? "")} {owner}께 전했어요.</b>
                      {embedded && r.status !== "rejected" && <>
                        <span aria-label={`진행 단계 ${steps.filter(({ i }) => i <= step).length}/${steps.length}`} className="mt-2 flex items-center gap-1">
                          {steps.map(({ i }) => <span key={i} className={`h-1.5 flex-1 rounded-full ${i <= step ? "bg-accent" : "bg-fill2"}`} />)}
                        </span>
                        <span className="mt-1 flex justify-between text-caption text-ink2">{steps.map(({ name, i }) => <span key={name} className={i === step ? "font-bold text-ink" : ""}>{name}</span>)}</span>
                      </>}
                      {care && isCare && (
                        <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-footnote">
                          {(care.care_date || care.date_unclear) && <div className="contents"><dt className="text-ink2">날짜</dt><dd className="font-semibold">{care.date_unclear ? "언제 할 일인지 날짜를 알려 주세요." : careDay(care.care_date!)}</dd></div>}
                          {r.type === "pickup" && care.pickup_method === "bus" && (
                            <>
                              <div className="contents"><dt className="text-ink2">하원 방법</dt><dd className="font-semibold">통학버스</dd></div>
                              <div className="contents"><dt className="text-ink2">배정 정류장</dt><dd className="font-semibold">{care.bus_stop_name || "하원 버스 미배정"}</dd></div>
                            </>
                          )}
                          {fields.map((f) => (
                            <div key={f.key} className="contents">
                              <dt className="text-ink2">{f.label}</dt>
                              <dd className="font-semibold">{careValue(care, f.key) || <span className="font-normal text-ink2">비워 둠</span>}</dd>
                            </div>
                          ))}
                        </dl>
                      )}
                      {otherMeds.length > 0 && <span className="mt-2 block">같은 날 먹일 다른 약도 따로 전했어요.{otherMeds.map((x) => <Link key={x.id} to={`/parent/requests/${x.id}`} className="block font-semibold text-accent-ink underline underline-offset-2">{x.title || "다른 약"}</Link>)}고치거나 취소할 때는 약마다 해 주세요.</span>}
                      {otherDays.length > 0 && <span className="mt-2 block"><Days items={otherDays} />에도 같은 부탁을 따로 전했어요. 고치거나 취소할 때는 날마다 해 주세요.</span>}
                      {now && <span className="mt-2 block">{now}</span>}
                      {!now && !closed && step < 2 && !canConfirm && r.status !== "needs_info" && <span className="mt-2 block">{owner}이 확인하고 있어요. 답이 오면 알림으로 알려 드리고, <RequestsTabLink />에서도 볼 수 있어요.</span>}
                    </BuddyLine>
                  )}
                  {(d.linked ?? []).filter((x) => x.why === "split" && (x.message_id ? x.message_id === m.id : firstMine)).map((x) => <SplitLine key={x.id} x={x} />)}
                </Fragment>
              );
            })}
            {r && isReading(r) && <BuddyLine><RequestReading /></BuddyLine>}
            {thinking && <BuddyThinking label="보내신 글을 읽고 있어요" />}

            {/* 처리할 수 없는 요청(보호자가 취소한 것 제외): 선생님이 남긴 이유를 그대로 전한다 */}
            {/* #681 태웅님 4번: 취소한 상담은 서버가 주는 취소 이유(consultation.cancellations)를 그대로 보여 준다. 다시 잡은 상담은 이력이 둘 이상이라 글 사이에 시각 순서로 모두 넣는다 */}
            {cancelsBetween(cancels, d.messages.at(-1)?.created_at).map((c) => <CancelLine key={c.id} c={c} />)}
            {r.status === "rejected" && !cancelled && !cancels.length && <BuddyLine>선생님이 이 요청은 처리하기 어렵대요.{d.rejection?.reason_text ? <><br />“{d.rejection.reason_text}”</> : null}</BuddyLine>}

            {/* 상담: 시간 고르기는 칩, 고른 시간은 내 말풍선, 확정은 버디 */}
            {r.type === "consultation" && d.consultation && <ConsultSlots requestId={requestId ?? ""} status={r.status} consultation={d.consultation} onSay={(t, error) => add({ who: "buddy", text: t, error })} />}
            {chosen.length > 0 && !booking && <BuddyLine>고른 시간을 선생님께 전했어요. 선생님이 하나로 확정하면 알림으로 알려 드리고, <RequestsTabLink />에서도 볼 수 있어요.</BuddyLine>}
            {booking && <BuddyLine>{confirmedLine(booking, slotLabel(booking.period))}</BuddyLine>}

            {/* 선생님이 더 알고 싶어 할 때(상담 시간 고르기 제외) */}
            {r.status === "needs_info" && r.type !== "consultation" && !post.isPending && <BuddyLine live>선생님이 더 알고 싶은 게 있어요. 아래에 이어서 적어 주세요.</BuddyLine>}
            {/* 문의 답이 오면 이어서 물어볼 수 있다고 알려 준다 */}
            {r.type === "inquiry" && r.status === "sent_or_booked" && !post.isPending && <BuddyLine live>더 궁금한 게 있으면 이어서 물어보세요.</BuddyLine>}

            {/* 이번 화면에서 주고받은 말 */}
            {log.map((x, i) => (x.who === "me" ? <Mine key={i}>{x.text}</Mine> : <BuddyLine key={i}><span className={x.error ? "text-danger" : undefined}>{x.text}</span></BuddyLine>))}

            {/* 투약·귀가 고치기·취소(12/03 1A): 칩으로 시작해 대화로 */}
            {careEditable && fixed && !editing && !asking && !cancel.isPending && (
              <button type="button" data-quick data-tone="quiet" className="mx-auto block" onClick={() => { setFixed(false); }}>더 고칠 게 있어요</button>
            )}
            {careEditable && !fixed && !editing && !asking && !cancel.isPending && (
              <Decide q={`${label} 요청에서 바꿀 게 있나요?`}><Quick items={[["edit", "고칠래요", "act"], ["cancel", "취소할래요", "danger"]]} onPick={(v) => { add({ who: "me", text: v === "edit" ? "고칠래요" : "취소할래요" }); if (v === "edit") setEditing("pick"); else setAsking("cancel"); }} /></Decide>
            )}
            {careEditable && editing === "pick" && (
              <>
                <Decide q="무엇을 고칠까요?"><Quick items={[...[DAY, ...fields].map((f) => [f.key, f.label, "pick"] as [string, string, QuickTone]), ...(r.type === "pickup" ? [care?.pickup_method === "bus" ? (["to_person", "직접 하원", "pick"] as [string, string, QuickTone]) : (["pickup_method", "통학버스", "pick"] as [string, string, QuickTone])] : []), ["stop", "그만둘래요", "quiet"]]} onPick={(v) => { if (v === "pickup_method") return save({ key: "pickup_method", label: "하원 방법", q: "하원 방법을 바꿀까요?", placeholder: "" }, "bus", "통학버스"); if (v === "to_person") { add({ who: "buddy", text: "무엇을 고칠까요?" }, { who: "me", text: "직접 하원" }); setEditing("pickup_name"); setNewName(null); setCalendar(false); setText(""); setTimeout(() => box.current?.focus(), 50); return; } const f = [DAY, ...fields].find((x) => x.key === v); add({ who: "buddy", text: "무엇을 고칠까요?" }, { who: "me", text: f ? f.label : "그만둘래요" }, ...(f ? [] : [{ who: "buddy" as const, text: "그대로 둘게요." }])); setEditing(f ? f.key : null); setNewName(null); setCalendar(false); setText(""); if (f && f !== DAY) setTimeout(() => box.current?.focus(), 50); }} /></Decide>
              </>
            )}
            {careEditable && editField && <BuddyLine live>{editField.q}</BuddyLine>}
            {/* 할 날은 눌러서 고른다. 지금 날과 같은 부탁이 이미 있는 날은 빼고 보여 준다 */}
            {careEditable && pickingDay && !patch.isPending && (
              <>
                <Quick items={[...[kstDate(0), kstDate(1)].filter((x) => !takenDays.includes(x)).map((x) => [x, `${dayName(x)}${closedOn(x) ? " · 쉬는 날" : ""}`, "pick"] as [string, string, QuickTone]), ["other", "다른 날", "pick"]]} onPick={(v) => (v === "other" ? setCalendar(null) : save(DAY, v, careDay(v)))} />
                {calendar !== false && (
                  <div className="ml-[60px] grid justify-items-start gap-2">
                    <DayInput value="" onPick={setCalendar} />
                    {calendar && <div className="text-footnote"><ClosedNote days={[calendar]} /></div>}
                    {calendar && takenDays.includes(calendar) ? <p className="text-footnote text-ink2">그날은 이미 같은 부탁이 있어요. 다른 날을 골라 주세요.</p>
                      : <button type="button" data-quick data-tone="main" disabled={!calendar} className="disabled:opacity-40" onClick={() => calendar && save(DAY, calendar, careDay(calendar))}>{calendar ? `${careDay(calendar)}로 바꾸기` : "오늘부터 31일 뒤까지 고를 수 있어요"}</button>}
                  </div>
                )}
              </>
            )}
            {careEditable && editField && !patch.isPending && (
              <button type="button" data-quick data-tone="quiet" className="mx-auto block" onClick={() => { add({ who: "buddy", text: editField.q }, { who: "me", text: "그만둘래요" }, { who: "buddy", text: "그대로 둘게요." }); setEditing(null); setCalendar(false); setNewName(null); setText(""); }}>그만둘래요</button>
            )}
            {careEditable && asking === "cancel" && (
              <>
                <Decide q={`${label} 요청을 정말 취소할까요?`} sub="선생님께 취소했다고 알려요."><Quick items={[["yes", "취소할게요", "danger"], ["no", "아니요", "quiet"]]} onPick={(v) => { if (v === "yes") doCancel(); else { add({ who: "buddy", text: `${label} 요청을 정말 취소할까요? 선생님께 취소했다고 알려요.` }, { who: "me", text: "아니요" }, { who: "buddy", text: "그대로 둘게요." }); setAsking(null); } }} /></Decide>
              </>
            )}
            {/* 민원: 답을 보고 확인(12/03 4A — 대화 속 칩과 아래 버튼 둘 다). 확인하면 버디 말로 마무리 */}
            {canConfirm && (
              <>
                <Decide q="답을 보셨나요?" sub="확인하면 선생님이 마무리해요."><Quick items={[["ok", confirm.isPending ? "보내는 중" : "확인했어요", "main"], ["more", "더 물어볼래요", "quiet"]]} onPick={(v) => (v === "ok" ? doConfirm() : inline ? inline.onMore() : box.current?.focus())} /></Decide>
              </>
            )}
            {confirmed && (
              <>
                <Mine>확인했어요</Mine>
                <BuddyLine>확인했다고 선생님께 알렸어요. 선생님이 마무리하면 이 요청이 끝나요.</BuddyLine>
              </>
            )}

            {/* 완료를 되돌린 기록: 서버가 보호자에게도 보여 주는 이유(care.undone)를 그대로 */}
            {isCare && care?.undone && r.status !== "completed" && <BuddyLine>선생님이 {r.type === "medication" && care.undone.actual_time ? `${actualTimeLabel(care.undone)} 투약 ` : ""}완료 표시를 되돌렸어요.{care.undone.reason_text ? <><br />“{care.undone.reason_text}”</> : null}</BuddyLine>}

            {/* 투약·귀가 완료: 선생님이 남긴 한 줄(result_line)이 있으면 함께. 완료 '시각'은 실제 시각이 아니라 쓰지 않는다 */}
            {isCare && r.status === "completed" && <BuddyLine>{r.type === "medication" ? "투약을 마쳤어요." : "인계를 마쳤어요."}{care?.result_line ? <><br />{care.result_line}</> : null}</BuddyLine>}

            {cancelled && <BuddyLine>요청을 취소했다고 선생님께 알렸어요.{otherMeds.length > 0 && <><br />같은 날 먹일 다른 약은 그대로예요. 그 약도 취소하려면 위에서 약을 눌러 주세요.</>}{leftDays.length > 0 && <><br /><Days items={leftDays} /> 부탁은 그대로 남아 있어요. 그날도 취소하려면 날짜를 눌러 주세요.</>}</BuddyLine>}

            {(post.isPending || patch.isPending || cancel.isPending) && <BuddyThinking label="보내고 있어요" />}
            {/* 끝난 요청: 버디 말로 마무리하고, 더 할 말이 있으면 새로 이어서(previous_request_id) */}
            {closed && !confirmed && (
              <>
                <BuddyLine>{seenOnly ? "선생님이 글을 확인했어요." : "끝난 요청이에요."} 더 할 말이 있으면 {inline ? "아래에 적어" : "이어서 새로 말해"} 주세요.</BuddyLine>
                {!inline && <div className="ml-[60px]"><Link to={`/parent/requests/new?type=${r.type}&prev=${r.id}`} className="inline-flex h-10 items-center rounded-full border-[1.5px] border-sep bg-card px-3.5 text-footnote font-bold text-ink active:scale-[.97]">이어서 새로 말하기</Link></div>}
              </>
            )}
            <div ref={end} className="scroll-mb-[160px] lg:scroll-mb-[120px]" />
          </div>

          {/* 아래 고정: 민원 확인 버튼(대화 속 칩과 같은 동작) + 입력창. 고치는 중이면 입력창이 그 칸을 받는다 */}
          {(!inline || (inline.active && asksField)) && <div data-bottom-bar className="glass fixed inset-x-0 bottom-[calc(64px+env(safe-area-inset-bottom))] z-20 border-t border-sep bg-bar px-4 py-2.5 backdrop-blur-xl lg:left-[232px] lg:bottom-0 lg:border-0 lg:bg-transparent lg:bg-gradient-to-t lg:from-page lg:from-55% lg:to-transparent lg:px-6 lg:pb-7 lg:pt-10 lg:shadow-none lg:backdrop-blur-none">
            {/* #681 10번: 폭 360에서 입력 칸이 제 기본 폭(cols)만큼 버티며 보내기 버튼을 밀어내던 것. 칸을 화면 폭 안에 묶는다 */}
            <div className="mx-auto grid max-w-[680px] grid-cols-[minmax(0,1fr)] gap-2">
              {canConfirm && !inline && <PrimaryButton loading={confirm.isPending} onClick={doConfirm}>확인했어요</PrimaryButton>}
              {embedded && onNew && (
                <button type="button" onClick={onNew} className="mx-auto flex h-8 items-center gap-1 rounded-full bg-fill px-3 text-footnote font-semibold text-ink active:scale-[.97]"><Icon name="plus" className="size-3.5" />다른 내용 새로 말하기</button>
              )}
              {!closed && (
                <form className="flex min-w-0 items-end gap-2" onSubmit={(e) => { e.preventDefault(); submit(); }}>
                  <textarea ref={box} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit(); } }} rows={1} maxLength={asksField ? 100 : 2000} aria-label={asksField ? `${editField.label} 고치기` : "이어서 말하기"}
                    placeholder={asksField ? editField.placeholder : r.type === "consultation" ? "상담하고 싶은 내용을 더 적어 주세요" : "이어서 말하기"}
                    className="max-h-32 min-h-11 w-0 min-w-0 flex-1 resize-none rounded-[22px] border-[1.5px] border-line bg-card px-4 py-2.5 text-body outline-none focus:border-accent lg:shadow-card" />
                  <button type="submit" aria-label="보내기" disabled={!text.trim() || post.isPending || patch.isPending} className="grid size-11 shrink-0 place-items-center rounded-full bg-brand-fill text-on-brand active:scale-95 disabled:opacity-40"><Icon name="chevR" className="size-5 -rotate-90" /></button>
                </form>
              )}
            </div>
          </div>}
        </>
      )}
      </QueryState>
    </div>
  );
}
