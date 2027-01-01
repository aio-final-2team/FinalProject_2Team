/* 학부모 v2 · 유치온 친구. 캔버스 P5(종류 고르기) · P12(보내기 전에 확인) 형태 그대로.
   공용 인계 12/22 '학부모 화면 설계 기준'을 따른다:
   - 아이와 날짜를 입력창 가까이 표시하고, 다자녀는 보내기 전에 아이를 확인한다.
   - 질문은 AI(POST /parent/ask)가 무엇을·언제 것을 찾을지만 정하고, 내용은 기존 API의 기록 그대로 보여 준다(BuddyFound). 기록에 없으면 없다고 말하고 '선생님께 묻기'로 잇는다.
     서버의 답을 받지 못하면(인터넷 끊김·8초 넘김. 서버는 늦어도 7.2초에 답한다) 찾지 않고 연결을 확인해 달라고 한다.
     AI를 못 쓰면(동의 없음·실패) 알림장은 아래 낱말 대역으로 찾고('이번 주·어제·12월 22일' 같은 날짜는 코드가 읽는다), 전할 일의 종류를 못 정하면 문의로 전한다.
   - 선생님께 보낼 요청은 확인 카드로 보여 주고, 보호자가 누른 뒤 접수한다. 접수 응답이 온 뒤에만 '선생님께 전했어요'.
   - 전한 뒤에 이어 쓴 말도 AI가 먼저 읽는다(12/30). 전한 요청은 대화의 한 칸으로 남고, 새 부탁이면 다시 확인 카드, 전한 글에 보태는 말이면 그 요청에 붙이고 붙였다고 알린다.
     전할 것도 물을 것도 없는 말("야")은 선생님께 보내지 않고 지금 상태를 답한다. AI가 답하지 못하면 첫 말과 같이 문의로 확인한다.
   - 투약 양·시간은 보호자가 쓴 그대로 보낸다(짐작하지 않음). */
import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState, type FormEvent, type MouseEvent, type ReactNode } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { api, ApiError } from "@/api/client";
import { useNoteReply } from "@/api/notes";
import { RequestThread } from "@/v2/parent/RequestThread";
import { RELATION_LABEL } from "@/api/account";
import { addToSent, TYPE_LABEL, useCreateRequest, useMyRequests, usePickupGuardians, type CareInput, type RequestDetail, type RequestSummary, type RequestType } from "@/api/requests";
import { kstDate } from "@/api/staff";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { clockMinutes, findTime, kstMinutes, toHHMM } from "@/v2/live/careClock";
import { nameI, type DailyNote } from "@/domain/notes";
import { hasDirtyDraft } from "@/lib/draftGuard";
import { useSheetBack } from "@/components/useSheetBack";
import { Ic } from "./ParentV2Layout";
import * as ParentData from "./data";
import { dayFull, dayName, Found, remainingLine, spans, type Plan, type PlanSend, type What } from "./BuddyFound";
import { changedLine, ClosedNote, DayPick, daysOf, readDays, whenOf, type When } from "./careDays";
import { OrgCallCard } from "./OrgCall";
import { isReading, RequestReading } from "./RequestReading";
import { medOf, Meds, type Med } from "./meds";
import { guardianChips } from "./guardianChips";
import { buddyChips, type BuddyChip } from "./buddyChips";
import { quoted } from "./quoted";
import { statusKind } from "./Todo";
import {
  clearBuddyHistory,
  EMPTY_HISTORY,
  historyKey,
  readBuddyHistory,
  saveScrollAt,
  takeScrollAt,
  writeBuddyHistory,
  type BuddyTurn,
  type DraftTurn,
  type Kind,
  type Sent,
} from "./buddyHistory";
import { CancelCard, canLinkPrev, classifyCancelTargets, irreversibleLine } from "./BuddyCancel";
import { compareCurrentRequests, isFreshAnswer, isPastRequest, isUrgentWaiting, mergeRequestDetail, needsParentAction, useReadAnswer, useUnreadRequestIds } from "./requestState";

const { BUDDY, isOpen, md, ro, useChild, useNotesOn } = ParentData;
const KINDS: RequestType[] = ["inquiry", "consultation", "complaint", "medication", "pickup"];
const ASK: Record<Kind, string> = {
  inquiry: "궁금한 점을 적어 주세요. 선생님이 확인하고 답해 드려요.",
  consultation: "상담하고 싶은 내용과 편한 때를 적어 주세요. 고를 수 있는 시간이 나오면 알려 드려요.",
  complaint: "불편했던 점을 적어 주세요. 선생님이 확인하고 답해 드려요.",
  medication: "약에 대해 알려 주세요. 약 이름, 양, 먹일 시간이 있으면 같이 적어 주세요.",
  pickup: "누가 언제 데리러 오는지 알려 주세요.",
  reply: "선생님께 남길 답장을 적어 주세요.",
};
const FORM: Partial<Record<Kind, string>> = {
  medication: "약 이름, 양, 먹일 시간을 적어 주세요. 선생님이 확인한 뒤 먹여요.",
  pickup: "누가 언제 데리러 오는지 적어 주세요.",
};
const CARE: Partial<Record<Kind, { key: keyof CareInput; label: string; ph: string }[]>> = {
  medication: [{ key: "medication_name", label: "약", ph: "예: 감기 시럽" }, { key: "medication_dose", label: "양", ph: "약 봉투에 적힌 대로" }, { key: "medication_time", label: "시간", ph: "예: 점심 먹은 뒤" }],
  pickup: [{ key: "pickup_name", label: "오는 분", ph: "예: 김미영" }, { key: "pickup_relation", label: "관계", ph: "예: 할머니" }, { key: "pickup_time", label: "시간", ph: "예: 16:30" }],
};
/* 자주 쓰는 값은 눌러서 넣는다(12/22 성주 C안). 약의 양은 약 봉투대로 적어야 해서 칩이 없다.
   오는 분은 등록된 인계자를 먼저 보여 주고(고르면 pickup_guardian_id), 관계는 흔한 말만 */
const QUICK: Partial<Record<keyof CareInput, string[]>> = {
  medication_time: ["점심 먹은 뒤", "간식 먹은 뒤", "낮잠 자기 전"],
  pickup_relation: ["엄마", "아빠", "할머니", "할아버지", "이모"],
  pickup_time: ["15:30", "16:00", "16:30", "17:00"],
};
/* AI를 못 쓸 때의 대역: 알림장에서 찾아 답할 질문과, 그때 볼 것 */
const LOOKUP: { re: RegExp; what: What }[] = [
  { re: /먹|간식|점심|식사|식단|밥/, what: "meal" },
  { re: /준비물|챙겨|가져/, what: "supplies" },
  { re: /투약|약 먹|약은/, what: "medication" },
  { re: /하원했|귀가했/, what: "pickup" },
  { re: /어땠|오늘 하루|지내|지냈|친구|놀|활동|알림장/, what: "child_day" },
];
const DOW = "월화수목금토일";
/** 전할 것도 물을 것도 없는 말에 답하는 지금 상태 한 줄 */
function stateLine(type: RequestType, d?: RequestDetail, summary?: RequestSummary) {
  const s = d?.request.status ?? summary?.status;
  const res = d?.request.resolution ?? summary?.resolution;
  if (s === "rejected" && res === "cancelled") return "취소된 부탁이에요. 더 전할 말이 있으면 적어 주세요.";
  if (s === "completed" || s === "rejected") return "앞서 전한 요청은 끝났어요. 더 전할 말이 있으면 적어 주세요.";
  if (s === "needs_info") return type === "consultation" && d?.consultation?.slots.length ? "선생님이 상담 시간을 보내 드렸어요. 위에서 골라 주세요." : "선생님이 더 알고 싶은 게 있어요. 위를 보고 적어 주세요.";
  if (s === "sent_or_booked") return type === "consultation" ? "상담 시간이 정해졌어요. 위에서 볼 수 있어요." : "선생님 답이 와 있어요. 위에서 볼 수 있어요.";
  if (CARE[type]) return s === "assigned" ? `선생님이 확인했어요. ${type === "medication" ? "투약" : "인계"}하면 알림으로 알려 드릴게요.` : "선생님께 잘 전해졌어요. 선생님이 확인하면 알림으로 알려 드릴게요.";
  return "선생님께 잘 전해졌어요. 선생님이 확인하고 있고, 답이 오면 알림으로 알려 드릴게요.";
}
/** 대역의 날짜 읽기. 이번 주·지난주·어제·그저께·내일·월요일·12월 22일·12/22. 못 읽으면 null(기본 날) */
function ruleRange(t: string, today: string): [string, string] | null {
  const add = (d: string, n: number) => new Date(Date.parse(`${d}T00:00:00Z`) + n * 86_400_000).toISOString().slice(0, 10);
  const monday = add(today, -((new Date(`${today}T00:00:00Z`).getUTCDay() + 6) % 7));
  if (/지난\s?주/.test(t)) return [add(monday, -7), add(monday, -1)];
  if (/이번\s?주|요\s?며칠/.test(t)) return [monday, today];
  if (/그저께|그제/.test(t)) return [add(today, -2), add(today, -2)];
  if (/어제/.test(t)) return [add(today, -1), add(today, -1)];
  if (/내일/.test(t)) return [add(today, 1), add(today, 1)];
  const m = t.match(/(1[0-2]|0?[1-9])\s*(?:월\s*|\/)(3[01]|[12]\d|0?[1-9])/);
  if (m) { const d = `${today.slice(0, 4)}-${m[1].padStart(2, "0")}-${m[2].padStart(2, "0")}`; return [d, d]; }
  const w = t.match(/([월화수목금])요일/);
  if (w) { const d = add(monday, DOW.indexOf(w[1])); return [d, d]; }
  return null;
}
const OFFER: Record<Kind, string> = {
  inquiry: "선생님께 이렇게 여쭤볼까요?",
  consultation: "상담 요청을 선생님께 보낼까요?",
  complaint: "불편했던 점을 선생님께 전할까요?",
  medication: "투약 요청으로 정리했어요. 약 이름, 양, 시간을 확인해 주세요.",
  pickup: "하원 요청으로 정리했어요. 오는 분과 시간을 확인해 주세요.",
  reply: "선생님께 이렇게 답장할까요?",
};

type Turn = BuddyTurn;
type PendingCare = { childId?: string; kind: Kind; body: string; dates: string[]; care: CareInput; meds?: Med[] };
type OpenCard = { type: RequestType; body: string; dates: string[]; care?: CareInput; meds?: Med[]; person_chosen?: boolean };
const cleanCare = (c?: CareInput | null): CareInput =>
  Object.fromEntries(Object.entries(c ?? {}).flatMap(([k, v]) => (typeof v === "string" && v.trim() ? [[k, v.trim()]] : []))) as CareInput;

export default function BuddyV2() {
  const [params] = useSearchParams();
  const noteDate = params.get("note");
  const date = noteDate ?? kstDate(0);
  const { child, kids, pick } = useChild();
  const notes = useNotesOn(date);
  const note = notes.data?.find((n) => n.child_id === child?.id);
  const asked = params.get("type");
  const prev = params.get("prev"); /* #681 5번: 끝난 요청에 이어서 새로 말하면 앞 요청을 같이 보낸다 */
  const first: Kind | null = KINDS.find((k) => k === asked) ?? null;
  /* 종류를 미리 정한 경우(요청 탭의 '상담 신청' 등)에만 다음 한 마디를 그 종류로 정리한다 */
  /* 홈 하원·투약 칸의 [부탁하기](form=1): 한 마디 묻지 않고 보내기 전 확인 칸을 바로 연다(12/23 성주) */
  const form = first != null && params.get("form") === "1";
  const todayStr = kstDate(0);
  const persist = !first && !form && !prev;
  const storeKey = persist && child?.id ? historyKey(child.id, noteDate) : null;
  const [initial] = useState(() => (storeKey ? readBuddyHistory(storeKey, todayStr) : EMPTY_HISTORY));
  /* 끝난 요청의 '이어서 새로 말하기'(prev)는 앞 요청의 종류일 뿐 보호자가 고른 종류가 아니다. 다음 말은 AI가 무엇인지 판단한다
     (먹인 투약을 "취소해 주세요"가 새 투약 부탁으로 정리되던 것) */
  const [kind, setKind] = useState<Kind | null>(form || prev ? null : first);
  const [turns, setTurns] = useState<Turn[]>(() =>
    form && first
      ? [{ id: 0, text: FORM[first] ?? ASK[first], forDraft: true }, { id: 1, draft: { kind: first, body: "" } }]
      : first
        ? [{ id: 0, text: ASK[first] }]
        : initial.turns,
  );
  const [used, setUsed] = useState<string[]>(() => (persist ? initial.used : []));
  const [hasRestored, setHasRestored] = useState(() => persist && initial.turns.length > 0);
  const [typing, setTyping] = useState(false);
  const [text, setText] = useState("");
  const [editing, setEditing] = useState<string[]>([]); /* 약·시간을 고치는 중인 요청. 그동안 입력칸은 그 칸을 받는다 */
  const [opened, setOpened] = useState<{ id: string; action?: "edit" | "cancel" | "reply" } | null>(null);
  const [dismissed, setDismissed] = useState(false);
  const [leaveOpened, setLeaveOpened] = useState<(() => void) | null>(null);
  useSheetBack(!!leaveOpened, () => setLeaveOpened(null));
  const requests = useMyRequests();
  const { unread, isPending: notisPending } = useUnreadRequestIds();
  const openedReq = opened ? (requests?.data?.items ?? []).find((r) => r.id === opened.id) : undefined;
  useReadAnswer(openedReq);
  const qc = useQueryClient();
  const sent = turns.flatMap((t) => (t.sent ? [t.sent] : []));
  const detailOf = (rid: string) => qc.getQueryData<RequestDetail>(["request", rid]);
  const summaryOf = (rid: string) => (requests?.data?.items ?? []).find((r) => r.id === rid);
  const liveSent = sent.filter((s) => {
    const st = detailOf(s.id)?.request.status ?? summaryOf(s.id)?.status;
    return st !== "completed" && st !== "rejected";
  });
  const pending = useRef<Record<number, PendingCare>>({});
  const id = useRef(Math.max(2, ...initial.turns.map((t) => t.id + 1)));
  const loadedKey = useRef<string | null>(storeKey);
  const dayRef = useRef(todayStr);
  const seenAt = useRef<{ id: number; top: number } | null>(storeKey ? takeScrollAt(storeKey) : null);
  const emptyGroups = useRef<Record<number, number>>({});
  const end = useRef<HTMLDivElement>(null);
  const body = useRef<HTMLElement>(null);
  const dock = useRef<HTMLDivElement>(null);
  const openedBox = useRef<HTMLDivElement>(null);
  const following = useRef(!seenAt.current);
  const said = useRef<string[]>(persist ? initial.said : []); /* 이 대화에서 앞서 쓴 글(최대 3개). '그날' 같은 말을 AI가 풀 때만 쓴다 */
  const shown = useRef<{ from: string; to: string }[]>(persist ? initial.shown : []); /* 바로 앞 답에서 보여 준 기간. "사진은요?"처럼 이어 물으면 서버가 이 기간을 이어 쓴다 */
  const talk = useRef(0); /* 지금 대화 번호. 아이를 바꾸거나 새로 시작하면 늘어나고, 앞 대화에서 기다리던 답은 버린다(첫째 부탁이 둘째 카드로 가지 않게) */
  const input = useRef<HTMLInputElement>(null);
  const name = child ? nameI(child.display_name) : "아이";
  const suggest = buddyChips(name, !!noteDate, used);
  /* 진행 중이거나 아직 안 읽은 답장이 있는 요청만 고른 아이 기준으로 추린다. 요청 탭과 같은 기준(isPastRequest·useBookedConsults)을 쓴다 */
  const isMyChild = (r: RequestSummary) => !!child && (kids.length > 1 ? r.child_id === child.id : !r.child_id || r.child_id === child.id);
  const myItems = (requests?.data?.items ?? []).filter(isMyChild);
  const consults = typeof ParentData.useBookedConsults === "function" ? ParentData.useBookedConsults(myItems) : null;
  const active = myItems
    .filter((r) => !isPastRequest(r, { unread, today: todayStr, consultOver: consults?.isOver }))
    .sort((a, b) => compareCurrentRequests(a, b, unread));
  const highlighted = active[0];
  const currentLoading = notisPending || !!consults?.loading;
  const showCurrentError = !opened && !dismissed && !noteDate && !first && !prev && !turns.length && !!requests?.isError;
  const inTurns = !!highlighted && sent.some((s) => s.id === highlighted.id);
  const urgentOrAction = !!highlighted && (isUrgentWaiting(highlighted) || needsParentAction(highlighted) || isFreshAnswer(highlighted, unread));
  const showCurrent = !opened && !dismissed && !noteDate && !first && !prev && !currentLoading && !requests?.isError && !!highlighted && !inTurns && (!turns.length || (hasRestored && urgentOrAction));

  /* 출처 링크를 보고 돌아오면 사용자·아이별 대화를 복원하고, 확인 카드는 빼고 저장한다(그날 것만 유지) */
  useEffect(() => {
    if (!storeKey) return;
    const nowDay = kstDate(0);
    if (loadedKey.current !== storeKey || dayRef.current !== nowDay) {
      loadedKey.current = storeKey;
      dayRef.current = nowDay;
      const saved = readBuddyHistory(storeKey, nowDay);
      id.current = Math.max(2, ...saved.turns.map((t) => t.id + 1));
      said.current = saved.said;
      shown.current = saved.shown;
      seenAt.current = takeScrollAt(storeKey);
      following.current = !seenAt.current;
      setHasRestored(saved.turns.length > 0);
      setTurns(saved.turns);
      setUsed(saved.used);
      return;
    }
    writeBuddyHistory(storeKey, { turns, used, said: said.current, shown: shown.current }, nowDay);
  }, [storeKey, turns, used]);

  /* 밤새 탭이 열려 있어 날이 바뀌면 포커스·복귀 시 어제 대화를 깨끗하게 비운다 */
  useEffect(() => {
    if (!storeKey) return;
    const checkDay = () => {
      const nowDay = kstDate(0);
      if (nowDay === dayRef.current) return;
      dayRef.current = nowDay;
      clearBuddyHistory(storeKey);
      following.current = true;
      seenAt.current = null;
      talk.current++;
      pending.current = {};
      emptyGroups.current = {};
      setTyping(false);
      setEditing([]);
      setOpened(null);
      setDismissed(false);
      setHasRestored(false);
      setTurns([]);
      setUsed([]);
      setKind(null);
      said.current = [];
      shown.current = [];
    };
    if (typeof window === "undefined" || typeof document === "undefined") return;
    const onVis = () => { if (!document.hidden) checkDay(); };
    window.addEventListener("focus", checkDay);
    document.addEventListener("visibilitychange", onVis);
    return () => {
      window.removeEventListener("focus", checkDay);
      document.removeEventListener("visibilitychange", onVis);
    };
  }, [storeKey]);

  /* 출처에서 돌아온 직후 보던 말풍선 위치로 맞춘다. 비동기 조회로 높이가 커져도 손을 대기 전까지 유지한다 */
  useEffect(() => {
    if (typeof window === "undefined") return;
    const stop = () => { seenAt.current = null; };
    const events = ["wheel", "touchstart", "keydown", "pointerdown"] as const;
    events.forEach((e) => window.addEventListener(e, stop, { passive: true }));
    return () => events.forEach((e) => window.removeEventListener(e, stop));
  }, []);
  const restoreSeen = () => {
    if (!seenAt.current || !body.current) return false;
    const el = body.current.querySelector<HTMLElement>(`[data-turn="${seenAt.current.id}"]`);
    if (!el) return false;
    const scroller = document.scrollingElement;
    if (scroller) scroller.scrollTop += el.getBoundingClientRect().top - seenAt.current.top;
    return true;
  };
  const keepScroll = (e: MouseEvent) => {
    if (!storeKey) return;
    const target = e.target as HTMLElement;
    const turn = target.closest("a") && target.closest<HTMLElement>("[data-turn]");
    if (turn?.dataset.turn) saveScrollAt(storeKey, Number(turn.dataset.turn), turn.getBoundingClientRect().top);
  };

  /* 입력칸·새로 말하기·아래 메뉴가 차지한 실제 자리만 비운다. 지난 말을 읽으면 따라가지 않는다. */
  useLayoutEffect(() => {
    const el = body.current, tail = end.current;
    if (!el || !tail) return;
    let frame = 0;
    const getBar = () => (dock.current?.isConnected && !dock.current.hidden ? dock.current : null) ?? el.querySelector<HTMLElement>("[data-bottom-bar]");
    const bar = getBar();
    const bottom = () => getBar()?.getBoundingClientRect().top ?? window.innerHeight;
    const measure = () => {
      const covered = Math.max(0, window.innerHeight - bottom());
      el.style.setProperty("padding-bottom", `${covered}px`, "important");
      tail.style.scrollMarginBottom = `${covered}px`;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        if (restoreSeen()) return;
        if (following.current && (turns.length > 0 || !!opened)) tail.scrollIntoView({ behavior: "auto", block: "end" });
      });
    };
    const scroll = () => {
      if (seenAt.current) return;
      following.current = tail.getBoundingClientRect().bottom <= bottom() + 24;
    };
    const observer = new ResizeObserver(measure);
    observer.observe(el, { box: "border-box" });
    if (bar) observer.observe(bar, { box: "border-box" });
    window.addEventListener("scroll", scroll, { passive: true });
    window.addEventListener("resize", measure);
    measure();
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
      window.removeEventListener("scroll", scroll);
      window.removeEventListener("resize", measure);
    };
  }, [turns, typing, editing.length, !!opened]);
  /* 아이를 바꾸면 쓰던 대화를 새 아이 대화에 섞지 않는다 */
  const switchKid = (k: string) => { if (k === child?.id) return; following.current = true; seenAt.current = null; talk.current++; pending.current = {}; emptyGroups.current = {}; setTyping(false); pick(k); setHasRestored(false); setTurns([]); setUsed([]); setKind(null); setText(""); setEditing([]); setOpened(null); setDismissed(false); said.current = []; shown.current = []; };
  /* 열린 요청 대화에서 돌아갈 때는 쓰던 글을 그대로 둔다. 다만 열린 요청 안에서 쓰던 답장이 있으면 지울지 먼저 묻는다 */
  const guardOpenedClose = (run: () => void) => {
    if (openedBox.current && hasDirtyDraft(openedBox.current)) {
      setLeaveOpened(() => run);
      return;
    }
    run();
  };
  const backFromOpened = () => guardOpenedClose(() => { setOpened(null); void qc.invalidateQueries?.({ queryKey: ["my-requests"] }); });
  const closeOpened = () => guardOpenedClose(() => { setOpened(null); setDismissed(true); });
  useEffect(() => {
    if (!leaveOpened || typeof window === "undefined") return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setLeaveOpened(null); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [leaveOpened]);
  /* '다른 내용 새로 말하기': 대화가 있던 화면을 비우면 현재 요청 카드를 다시 볼 수 있게 하고, 이미 비어 있으면 카드를 접는다 */
  const restart = () => {
    const hadTurns = turns.length > 0;
    if (storeKey) clearBuddyHistory(storeKey);
    following.current = true;
    seenAt.current = null;
    talk.current++;
    pending.current = {};
    emptyGroups.current = {};
    setTyping(false);
    setEditing([]);
    setOpened(null);
    setDismissed(!hadTurns);
    setHasRestored(false);
    setTurns([]);
    setUsed([]);
    setKind(null);
    setText("");
    said.current = [];
    shown.current = [];
  };

  const add = (ts: Omit<Turn, "id">[]) => {
    const olds = Object.values(pending.current);
    const old = olds.length === 1 ? olds[0] : undefined;
    pending.current = {};
    const next = ts.map((t) => {
      const d = t.draft;
      const same = child?.id && old?.childId === child.id && old.kind === d?.kind;
      // 새 투약 값이 하나라도 있으면 앞 약·양·시간 전체를 이어받지 않는다.
      const keep = !d?.typed && same && !(d?.kind === "medication" && Object.values(d.fill ?? {}).some(Boolean)) ? old.care : undefined;
      return { ...t, id: id.current++, ...(d ? { draft: { ...d, keep: d.keep ?? keep } } : {}) };
    });
    setTurns((x) => [...x.filter((t) => !t.draft), ...next]);
  };
  const openSnaps = (list: Turn[]): PendingCare[] => list.flatMap((t) => {
    const d = t.draft;
    if (!d || d.kind === "reply") return [];
    const cur = pending.current[t.id];
    if (cur && cur.childId === child?.id) return [cur];
    return [{ childId: child?.id, kind: d.kind, body: d.body, dates: CARE[d.kind] ? daysOf(d) : d.date ? [d.date] : [], care: d.typed ?? d.fill ?? {}, meds: d.meds }];
  });
  const toOpenCards = (snaps: PendingCare[]): OpenCard[] => snaps.slice(0, 6).map((s) => {
    /* 등록된 분을 골라 둔 카드는 골랐다는 것만 알린다. 이름과 관계는 AI로 보내지 않고 답을 받은 뒤 화면이 잇는다 */
    const { pickup_guardian_id: chosen, ...told } = cleanCare(s.care);
    const care = chosen ? { ...told, pickup_name: undefined, pickup_relation: undefined } : told;
    const meds = s.kind === "medication" && (s.meds?.length ?? 0) > 1 ? s.meds!.flatMap((m) => (medOf(m) ? [medOf(m)!] : [])) : [];
    return { type: s.kind as RequestType, body: s.body, dates: s.dates, care, ...(meds.length > 1 ? { meds } : {}), ...(chosen ? { person_chosen: true } : {}) };
  });
  const insertAboveDrafts = (x: Turn[], meId: number, added: Omit<Turn, "id">[]) => {
    const meIdx = x.findIndex((t) => t.id === meId);
    const meTurn = meIdx >= 0 ? x[meIdx] : undefined;
    const rest = meIdx >= 0 ? x.filter((_, i) => i !== meIdx) : x;
    let at = rest.findIndex((t) => t.draft);
    if (at < 0) return [...x, ...added.map((t) => ({ ...t, id: id.current++ }))];
    while (at > 0 && rest[at - 1].forDraft) at--;
    return [...rest.slice(0, at), ...(meTurn ? [meTurn] : []), ...added.map((t) => ({ ...t, id: id.current++ })), ...rest.slice(at)];
  };
  /** 문의 카드를 하나 더 연다. 아직 보내지 않은 카드는 쓰던 값까지 그대로 둔다 */
  const askToo = (q: string) => setTurns((x) => insertAboveDrafts(x, -1, [{ text: OFFER.inquiry, forDraft: true }, { draft: { kind: "inquiry", body: q } }]));
  const later = (ts: Omit<Turn, "id">[]) => { const now = talk.current; setTyping(true); window.setTimeout(() => { if (talk.current !== now) return; setTyping(false); add(ts); }, 480); };
  const offer = async (k: Kind, body: string) => {
    if (k !== "medication" && k !== "pickup") return later([{ text: OFFER[k], forDraft: true }, { draft: { kind: k, body } }]);
    const now = talk.current;
    setTyping(true);
    const got = child ? await readDays(child.id, k, body) : null;
    if (talk.current !== now) return;
    setTyping(false);
    add([{ text: got?.urgent ? "선생님이 바로 확인하실 수 있게 먼저 전해 드릴게요." : OFFER[k], urgentCall: !!got?.urgent, forDraft: true },
      { draft: { kind: k, body, ...(got?.when ?? { unclear: true }), fill: got?.care, meds: got?.meds, parsed: true } }]);
  };
  /* 찾아봤는데 하나도 없을 때만 확인 카드를 띄운다(찾은 답 아래에는 늘 작은 '선생님께 묻기'가 있다) */
  const empty = (q: string) => () => add([{ text: noteDate ? OFFER.reply : "앱에 있는 기록에서는 찾지 못했어요. 선생님께 여쭤볼까요?", forDraft: true }, { draft: { kind: noteDate ? "reply" : "inquiry", body: q } }]);

  const justSent = ({ id: rid, type, text, dates }: Sent) => {
    const d = detailOf(rid);
    const days = d?.care ? [...(d.request.status === "rejected" ? [] : [d.care.care_date]), ...(d.linked ?? []).filter((x) => x.why === "day" && x.status !== "rejected").map((x) => x.care_date)].filter((x): x is string => !!x) : dates;
    return { type, text, dates: days, teacher_asked: d?.request.status === "needs_info" };
  };
  /** 전한 요청에 보탠다. 그새 끝난 요청이면 앞 요청에 이어 새로 전할 카드를 연다 */
  const attach = async (q: string, to: Sent): Promise<"added" | "closed" | "failed"> => {
    try { await addToSent(to.id, q); } catch (e) { return e instanceof ApiError && e.status === 409 ? "closed" : "failed"; }
    void qc.invalidateQueries?.({ queryKey: ["request"] });
    void qc.invalidateQueries?.({ queryKey: ["my-requests"] });
    return "added";
  };

  /** AI가 고른 계획. AI를 못 쓰면 낱말 대역으로 같은 모양을 만든다. 서버의 답을 받지 못했으면 null */
  const planFor = async (q: string, target?: Sent, openCards: OpenCard[] = []): Promise<Plan | null> => {
    const recent = said.current.slice(-3);
    said.current = [...said.current, q].slice(-3);
    let ai: Plan | null = null;
    try {
      ai = await api<Plan>("/api/v1/parent/ask", { method: "POST", signal: AbortSignal.timeout(8000), body: JSON.stringify({ child_id: child!.id, text: q, recent, opened_note_date: noteDate, previous_look: shown.current, ...(target ? { just_sent: justSent(target) } : {}), ...(openCards.length ? { open_cards: openCards } : {}) }) });
    } catch (e) {
      /* 서버가 답한 오류만 아래 대역으로 */
      if (!(e instanceof ApiError)) { said.current = said.current.filter((s) => s !== q); return null; }
    }
    if (ai?.source === "ai") { shown.current = ai.look.map(({ from, to }) => ({ from, to })); return ai; }
    shown.current = [];
    if (ai?.send) return ai; // 위험 여부를 확인하지 못했으면 조회보다 사람 확인이 먼저다.
    const hit = LOOKUP.find((l) => l.re.test(q));
    const [from, to] = ruleRange(q, kstDate(0)) ?? [date, date];
    return { source: "rule", look: hit ? [{ what: hit.what, from, to }] : [], send: null, risk_level: "normal", ...(openCards.length ? { cards_changed: false } : {}) };
  };

  const respond = (q: string, chipKind?: BuddyChip["kind"]) => {
    seenAt.current = null;
    following.current = true;
    setHasRestored(false);
    const nowDay = kstDate(0);
    const dayChanged = storeKey && dayRef.current !== nowDay;
    if (dayChanged) {
      dayRef.current = nowDay;
      clearBuddyHistory(storeKey);
      said.current = [];
      shown.current = [];
      setUsed([]);
    }
    const meId = id.current++;
    setTurns((x) => [...(dayChanged ? [] : x), { id: meId, me: q }]);
    if (chipKind) { setKind(chipKind); return later([{ text: ASK[chipKind] }]); }
    if (kind) { const k = kind; setKind(null); return void offer(k, q); }
    if (!child) return later([{ text: "아이 정보를 불러오고 있어요. 잠시 뒤 다시 말해 주세요." }]);
    setTyping(true);
    const now = talk.current;
    /* 되물은 요청이 있으면 그 요청, 없으면 마지막에 전한 진행 중 요청(또는 첫 화면의 되물음 카드)에 잇는다. 이미 끝난 요청이나 열려 있는 확인 카드가 있으면 첫 말처럼 읽는다 */
    const snaps = dayChanged ? [] : openSnaps(turns);
    const open = !dayChanged && turns.some((t) => t.draft);
    const highlightedTarget: Sent | undefined =
      !dayChanged && showCurrent && highlighted && highlighted.status === "needs_info" && KINDS.includes(highlighted.type as RequestType)
        ? {
            id: highlighted.id,
            type: highlighted.type as RequestType,
            text: detailOf(highlighted.id)?.request.body ?? highlighted.title ?? "",
            dates: highlighted.care_date ? [highlighted.care_date] : [],
          }
        : undefined;
    const to = dayChanged || open
      ? undefined
      : [...liveSent].reverse().find((s) => detailOf(s.id)?.request.status === "needs_info")
        ?? liveSent[liveSent.length - 1]
        ?? highlightedTarget;
    void planFor(q, to, toOpenCards(snaps)).then(async (p) => {
      if (talk.current !== now) return;
      if (!p) {
        /* 쓴 글은 입력창에 돌려주고(그사이 새로 쓴 글이 있으면 그 글을 둔다), 열려 있던 확인 카드도 그대로 둔다 */
        setTyping(false);
        setText((t) => t || q);
        return setTurns((x) => [...x, { id: id.current++, text: "인터넷 연결을 확인하고 다시 보내 주세요." }]);
      }
      const out: Omit<Turn, "id">[] = [];
      let cancelDraft: DraftTurn | null = null;
      const upcoming = (p.remaining ?? []).filter((l) => l.what === "supplies" && l.need && l.reason === "future");
      const looks = [...p.look, ...upcoming.filter((l) => !p.look.some((hit) => hit.what === "supplies" && hit.need === l.need))
        .map((l) => ({ what: l.what, from: l.need!, to: l.need!, need: l.need }))];
      const remaining = (p.remaining ?? []).filter((l) => !upcoming.includes(l));
      const keepCards = snaps.length > 0 && p.cards_changed === false;
      if (keepCards && !p.cancel) {
        /* 위험한지 확인하지 못한 글은 열어 둔 카드와 따로 바로 보낼 수 있게 한다 */
        const worry = p.source === "rule" && !!p.send;
        if (worry) out.push({ text: "선생님이 바로 확인하실 수 있게 먼저 전해 드릴게요." }, { draft: { kind: p.send!.type, body: q } });
        looks.forEach((l) => out.push({ look: l, q, askable: true }));
        if (remaining.length) out.push({ remaining });
        if (!worry && (p.source === "rule" || !looks.length && !remaining.length && !p.adds_to_sent)) out.push({ text: "아직 보내지 않은 글이 있어요. 위 카드를 확인하고 보내 주세요.", sendRaw: q });
        setTyping(false);
        return setTurns((x) => insertAboveDrafts(x, meId, out));
      }
      const rawSends: PlanSend[] = keepCards ? [] : p.sends?.length ? p.sends : p.send ? [p.send] : [];
      const firstSend = rawSends[0] ?? null;
      const question = p.source === "ai" && !!firstSend && ["medication", "pickup"].includes(firstSend.type) && !!(firstSend.question || p.look.length || p.remaining?.length);
      /* 날을 늘리는 부탁은 글에 약 이름이 없을 수 있어 앞서 전한 칸을 그대로 채운다 */
      const old = firstSend?.extends_sent && to ? detailOf(to.id)?.care : null;
      const keep = old ? Object.fromEntries([...(CARE[firstSend!.type] ?? []).map((f) => f.key), "pickup_guardian_id" as const].flatMap((k) => (old[k] ? [[k, k === "pickup_relation" ? RELATION_LABEL[old[k] as keyof typeof RELATION_LABEL] ?? old[k] : old[k]]] : []))) as CareInput : undefined;
      /* 앞서 약을 여럿 전했으면 늘리는 날에도 모두 전한다. 남은 약의 칸은 그 요청에 있다 */
      const more = old && to ? (detailOf(to.id)?.linked ?? []).filter((x) => x.why === "med" && x.status !== "rejected") : [];
      const rest = await Promise.all(more.map((x) => api<RequestDetail>(`/api/v1/requests/${x.id}`).then((d) => d.care, () => null)));
      if (talk.current !== now) return;
      const oldMeds = more.length ? [old, ...rest].flatMap((c) => { const m = c && medOf({ medication_name: c.medication_name ?? "", medication_dose: c.medication_dose ?? "", medication_time: c.medication_time ?? "" }); return m ? [m] : []; }) : undefined;
      const drafts: DraftTurn[] = rawSends.map((s, idx) => {
        const body = (p.cards_changed || rawSends.length > 1) && s.body?.trim() || q;
        const prev = p.cards_changed ? snaps[idx] : undefined;
        let fill: CareInput | undefined = s.care ?? undefined;
        let typed: CareInput | undefined;
        if (p.cards_changed) {
          const merged = cleanCare(s.care);
          if (s.type === "pickup" && prev?.kind === "pickup" && prev.care.pickup_guardian_id && merged.pickup_method !== "bus") {
            const same = (!merged.pickup_name || merged.pickup_name === prev.care.pickup_name?.trim())
              && (!merged.pickup_relation || merged.pickup_relation === prev.care.pickup_relation?.trim());
            if (same) Object.assign(merged, { pickup_guardian_id: prev.care.pickup_guardian_id }, prev.care.pickup_name && !merged.pickup_name ? { pickup_name: prev.care.pickup_name } : {}, prev.care.pickup_relation && !merged.pickup_relation ? { pickup_relation: prev.care.pickup_relation } : {});
          }
          // AI가 새로 버스로 읽은 카드는 보호자가 직접 하원 방법 단추를 눌러 확인하게 한다.
          if (s.type === "pickup" && merged.pickup_method === "bus" && prev?.care.pickup_method !== "bus") {
            const { pickup_method: _, ...rest } = merged;
            fill = merged; typed = rest;
          } else {
            fill = merged; typed = merged;
          }
        }
        return { kind: s.type, body, ...whenOf(s), fill, ...(typed ? { typed, parsed: true } : {}), meds: s.meds?.length ? s.meds : idx === 0 ? oldMeds : undefined, question: idx === 0 ? question : !!s.question, ...(idx === 0 && keep ? { keep } : {}) };
      });
      const send = drafts[0] ?? null;

      /* 급한 글이면 전화 안내가 먼저다(취소·새 부탁이 섞여도 전화 안내가 맨 위). */
      const urgentWithSend = (p.risk_level === "urgent" || p.source === "rule") && !!send;
      if (urgentWithSend) {
        out.push({ text: "선생님이 바로 확인하실 수 있게 먼저 전해 드릴게요.", urgentCall: p.risk_level === "urgent", forDraft: true });
      }

      if (p.cancel) {
        let items: RequestSummary[] = qc.getQueryData<{ items: RequestSummary[]; total: number }>(["my-requests"])?.items ?? [];
        try {
          const fresh = await qc.fetchQuery?.({
            queryKey: ["my-requests"],
            queryFn: () => api<{ items: RequestSummary[]; total: number }>("/api/v1/requests?size=100"),
          });
          if (fresh?.items) items = fresh.items;
        } catch {
          /* 최신 목록을 못 불러오면 캐시로 본다 */
        }
        if (talk.current !== now) return;
        const today = kstDate(0);
        const lastSentId = to?.id ?? sent[sent.length - 1]?.id ?? (showCurrent ? highlighted?.id : undefined);
        const grouped = classifyCancelTargets(items, {
          childId: child.id,
          multiChild: kids.length > 1,
          kind: p.cancel,
          justSentId: lastSentId,
          text: q,
          kids,
          today,
        });
        const otherNames = [...new Set(grouped.otherChildrenCancelable.map((r) => r.child_name).filter((n): n is string => !!n))];
        const otherChildrenNotice = grouped.otherChildrenCancelable.length > 0
          ? `${otherNames.length ? `${otherNames.join(", ")}에게도` : "다른 아이에게도"} 진행 중인 부탁이 ${grouped.otherChildrenCancelable.length}건 있어요. 아이를 바꾸거나 기록에서 확인해 주세요.`
          : undefined;
        if (grouped.cancelable.length > 0) {
          const doneJustSent = lastSentId ? grouped.irreversible.find((r) => r.id === lastSentId) : undefined;
          const completedToday = !doneJustSent ? grouped.completedToday : null;
          const irreversibleTarget = doneJustSent ?? completedToday;
          const notice = doneJustSent
            ? `방금 전한 ${TYPE_LABEL[doneJustSent.type] ?? doneJustSent.type}은 이미 마쳐서 취소할 수 없어요.`
            : completedToday
              ? `오늘(${dayFull(today)}) ${TYPE_LABEL[completedToday.type] ?? completedToday.type}은 이미 마쳐서 취소할 수 없어요. 아래 남은 부탁만 취소할 수 있어요.`
              : undefined;
          out.push({
            cancel: {
              kind: p.cancel,
              text: q,
              ids: grouped.cancelable.map((r) => r.id),
              justSentId: lastSentId,
              multiChild: kids.length > 1,
              moreCount: grouped.moreCount,
              ...(notice ? { notice } : {}),
              ...(otherChildrenNotice ? { otherChildrenNotice } : {}),
              ...(irreversibleTarget ? { irreversibleTarget: { id: irreversibleTarget.id, status: irreversibleTarget.status } } : {}),
            },
          });
        } else if (grouped.otherChildrenCancelable.length > 0 && grouped.irreversible.length === 0 && grouped.openOther.length === 0 && grouped.alreadyCancelled.length === 0) {
          const shownOther = grouped.otherChildrenCancelable.slice(0, 5);
          out.push({
            cancel: {
              kind: p.cancel,
              text: q,
              ids: shownOther.map((r) => r.id),
              multiChild: true,
              moreCount: Math.max(0, grouped.otherChildrenCancelable.length - shownOther.length),
              notice: `${child.display_name}에게는 취소할 부탁이 없고, ${otherNames.length ? `${otherNames.join(", ")}에게` : "다른 아이에게"} 진행 중인 부탁이 있어요.`,
            },
          });
        } else if (grouped.irreversible.length > 0) {
          const done = grouped.irreversible[0];
          if (send) {
            out.push({ text: irreversibleLine(done, true) });
          } else {
            out.push({ text: irreversibleLine(done), forDraft: true });
            cancelDraft = { kind: "inquiry", body: q, ...(canLinkPrev(done) ? { prev: done.id } : {}) };
          }
        } else if (grouped.openOther.length > 0) {
          if (send) {
            out.push({ text: "이미 보낸 문의·상담 신청은 바로 취소할 수 없어요. 아래 글로 선생님께 함께 전해 주세요." });
          } else {
            out.push({ text: "이미 보낸 문의·상담 신청은 바로 취소할 수 없어요. 선생님께 취소 뜻을 전할까요?", forDraft: true });
            cancelDraft = { kind: "inquiry", body: q };
          }
        } else if (grouped.alreadyCancelled.length > 0) {
          if (send) {
            out.push({ text: "앞서 말한 부탁은 이미 취소됐어요." });
          } else {
            out.push({ text: "이미 취소된 부탁이에요. 더 전할 말씀이 있으면 적어 주세요.", sendRaw: q });
          }
        } else if (send) {
          out.push({ text: "취소할 수 있는 진행 중인 부탁은 없어요." });
        } else {
          out.push({ text: "취소할 수 있는 진행 중인 부탁이 없어요. 선생님께 여쭤볼까요?", forDraft: true });
          cancelDraft = { kind: "inquiry", body: q };
        }
      }

      if (p.adds_to_sent && to && !p.cancel) {
        const done = await attach(q, to);
        if (talk.current !== now) return;
        if (done === "failed") {
          setTyping(false);
          setText((t) => t || q);
          return setTurns((x) => [...x, { id: id.current++, text: "덧붙여 전하지 못했어요. 쓴 글은 그대로 있어요. 다시 보내 주세요." }]);
        }
        if (done === "closed") {
          setTyping(false);
          return add([{ text: "앞서 전한 요청은 끝났어요. 이어서 새로 전할까요?", forDraft: true }, { draft: { kind: CARE[to.type] ? "inquiry" : to.type, body: q, prev: to.id } }]);
        }
        out.push({ text: "선생님께 덧붙여 전했어요.", ...(p.risk_level === "urgent" ? { urgentCall: true } : {}) });
        if (highlightedTarget && to.id === highlightedTarget.id && !sent.some((s) => s.id === to.id)) {
          out.push({ sent: to });
        }
      }

      if (urgentWithSend && drafts.length) {
        if (drafts.length > 1) out.push({ text: "부탁을 하나씩 나눠 정리했어요. 확인하고 각각 보내 주세요.", forDraft: true });
        drafts.forEach((d) => out.push({ draft: d }));
      } else if (p.source === "rule") {
        /* AI가 답하지 못했으면 낱말로 찾은 알림장만 보여 주고, 전할 일은 문의 카드로 확인한다 */
        p.look.forEach((l) => out.push({ look: l, q, askable: true }));
        out.push({ text: "글을 다 알아듣지 못했어요. 선생님께 그대로 전할까요?", forDraft: true }, { draft: { kind: noteDate ? "reply" : "inquiry", body: q, unclear: true } });
      } else {
        /* 찾을 것이 여럿이면 모두 비었을 때 한 번만 확인 카드를 띄운다. 전할 일이 있으면 그 카드가 이미 있다 */
        const groupId = !send && !p.adds_to_sent && !p.cancel && looks.length ? ++id.current : undefined;
        if (groupId !== undefined) emptyGroups.current[groupId] = looks.length;
        looks.forEach((l) => out.push({ look: l, q, askable: !send?.question, emptyGroup: groupId }));
        if (remaining.length) {
          out.push({ remaining });
        }
        if (drafts.length > 1) {
          out.push({ text: "부탁을 하나씩 나눠 정리했어요. 확인하고 각각 보내 주세요.", forDraft: true });
          drafts.forEach((d) => out.push({ draft: d }));
        } else if (send) out.push({ text: OFFER[send.kind], forDraft: true }, { draft: send });
        else if (cancelDraft) out.push({ draft: cancelDraft });
        else if (!p.cancel && !p.look.length && !p.remaining?.length && !p.adds_to_sent && (to || open)) {
          /* 할 말이 없는 말. 열어 둔 카드는 그대로 두고, AI가 잘못 읽었을 때 보낼 길을 작게 남긴다(문의로 보낸다) */
          setTyping(false);
          return setTurns((x) => [...x, {
            id: id.current++,
            text: to ? stateLine(to.type, detailOf(to.id), summaryOf(to.id)) : "아직 보내지 않은 글이 있어요. 위 카드를 확인하고 보내 주세요.",
            ...(to ? { statusFor: { id: to.id, type: to.type } } : {}),
            sendRaw: q,
          }]);
        } else if (!p.cancel && !p.look.length && !p.remaining?.length && !p.adds_to_sent) out.push({ text: noteDate ? OFFER.reply : "앱에 있는 기록에서는 찾을 수 없는 내용이에요. 선생님께 여쭤볼까요?", forDraft: true }, { draft: { kind: noteDate ? "reply" : "inquiry", body: q } });
      }
      setTyping(false);
      if (keepCards) setTurns((x) => insertAboveDrafts(x, meId, out));
      else add(out);
    });
  };
  /* 누른 단추만 id로 숨긴다. 입력창에 직접 쓰던 글은 그대로 둔다 */
  const tap = (chip: BuddyChip) => { setUsed((u) => [...u, chip.id]); respond(chip.label, chip.kind); };
  const submit = (e: FormEvent) => { e.preventDefault(); const q = text.trim(); if (!q) return; setText(""); respond(q); };
  const showChips = !typing && suggest.length > 0 && !kind && !turns.some((t) => t.draft);

  return (
    <>
      <header className="top">
        <div><h1 className="ttl">묻고 전하기</h1><p className="sub">알림장을 묻거나 선생님께 전할 말을 남겨요</p></div>
      </header>
      <main ref={body} className="body chat" role="log" aria-live="polite" aria-label="유치온 친구와 나눈 대화" onClickCapture={keepScroll}>
        <Them>
          <p className="bubble them">
            {noteDate
              ? <>{md(noteDate)} 알림장을 보고 계셨네요.<br />알림장 내용을 묻거나 선생님께 답장을 쓸 수 있어요.</>
              : <>{child ? `${name} 보호자님, ` : ""}안녕하세요.<br />오늘은 무엇이 궁금하세요?</>}
          </p>
        </Them>

        {showCurrentError && (
          <section className="card appear" aria-label="보낸 요청 불러오기 오류" style={{ marginLeft: 50, padding: "12px 14px", gap: 8 }}>
            <p className="small" role="alert" style={{ margin: 0 }}>보낸 요청을 불러오지 못했어요.</p>
            <div className="row">
              <button type="button" className="btn ghost" onClick={() => void requests.refetch?.()}>다시 불러오기</button>
            </div>
          </section>
        )}
        {showCurrent && highlighted && <CurrentRequest request={highlighted} others={active.filter((r) => r.id !== highlighted.id)} onOpen={(rid, action) => setOpened({ id: rid, action })} />}
        {opened && (
          <div ref={openedBox} className="teamfit thread">
            <div className="row" style={{ marginBottom: 4 }}>
              <button type="button" className="btn ghost" onClick={backFromOpened}>돌아가기</button>
            </div>
            <RequestThread key={`${opened.id}-${opened.action ?? ""}`} requestId={opened.id} embedded onNew={closeOpened} initialAction={opened.action} />
          </div>
        )}
        {!opened && turns.map((t) => t.me ? <p key={t.id} data-turn={t.id} className="bubble me appear">{t.me}</p> : t.sent ? (
          <div key={t.id} data-turn={t.id} className="teamfit thread"><RequestThread requestId={t.sent.id} embedded onNew={restart} inline={{ said: turns.flatMap((x) => (x.me ? [x.me] : [])), active: editing[editing.length - 1] === t.sent.id, onMore: () => input.current?.focus(),
            onEdit: (on) => { const rid = t.sent!.id; setEditing((x) => (on === x.includes(rid) ? x : on ? [...x, rid] : x.filter((v) => v !== rid))); } }} /></div>
        ) : t.cancel ? (
          <div key={t.id} data-turn={t.id}>
            <CancelCard
              ids={t.cancel.ids}
              text={t.cancel.text}
              notice={t.cancel.notice}
              multiChild={t.cancel.multiChild ?? kids.length > 1}
              moreCount={t.cancel.moreCount}
              moreKind={t.cancel.kind}
              otherChildrenNotice={t.cancel.otherChildrenNotice}
              irreversibleTarget={t.cancel.irreversibleTarget}
              onTellTeacher={(prevId, body) => add([{ text: OFFER.inquiry, forDraft: true }, { draft: { kind: "inquiry", body, ...(prevId ? { prev: prevId } : {}) } }])}
            />
          </div>
        ) : t.draft ? (
          <Draft key={t.id} {...t.draft} onCare={(v) => { pending.current[t.id] = v; }} prev={t.draft.prev ?? (sent.length ? null : prev)} note={note} childId={child?.id} childName={child?.display_name} others={kids.filter((k) => k.id !== child?.id).map((k) => k.display_name)}
            onCancel={() => { delete pending.current[t.id]; setTurns((x) => x.map((v) => v.id === t.id ? { id: v.id, text: "보내지 않았어요. 다시 말씀해 주시면 정리해 드릴게요." } : v)); }}
            onSent={(s, urgent) => {
              delete pending.current[t.id];
              setTurns((x) => {
                const idx = x.findIndex((v) => v.id === t.id);
                let keptUrgent = false;
                const kept = x
                  .filter((v) => v.id !== t.id)
                  .map((v, i) => {
                    if (v.urgentCall && v.forDraft && i < idx) {
                      keptUrgent = true;
                      return { ...v, forDraft: false };
                    }
                    return v;
                  });
                const extra: Turn[] = urgent && !keptUrgent ? [{ id: id.current++, text: "급한 일이면 답을 기다리지 말고 바로 전화해 주세요.", urgentCall: true }] : [];
                return [...kept, ...extra, { id: id.current++, sent: s }];
              });
            }} />
        ) : t.look && child ? (
          <Them key={t.id} appear turnId={t.id}><div className="bubble them" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <Found look={t.look} child={child} name={name} restored={t.restored}
              onAsk={t.askable ? () => askToo(t.q ?? "") : undefined}
              onEmpty={t.restored || t.emptyGroup === undefined ? undefined : () => {
                const g = t.emptyGroup!;
                if (g in emptyGroups.current && --emptyGroups.current[g] === 0) {
                  delete emptyGroups.current[g];
                  empty(t.q ?? "")();
                }
              }} />
          </div></Them>
        ) : t.remaining ? (
          <Them key={t.id} appear turnId={t.id}><div className="bubble them" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            <b>더 찾을 것</b>{t.remaining.map((item, i) => <span key={i}>{remainingLine(item)}</span>)}
          </div></Them>
        ) : (
          <Them key={t.id} appear turnId={t.id}><div className="bubble them" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {(() => {
              const line = t.statusFor ? stateLine(t.statusFor.type, detailOf(t.statusFor.id), summaryOf(t.statusFor.id)) : t.text;
              return t.urgentCall || t.sendRaw ? <>
                <span>{line}</span>
                {t.urgentCall && <OrgCallCard />}
                {t.sendRaw && <button type="button" className="lnk" style={{ alignSelf: "flex-start" }} onClick={() => { const raw = t.sendRaw!; setTurns((x) => x.map((v) => (v.id === t.id ? { ...v, sendRaw: undefined } : v))); askToo(raw); }}>선생님께 그대로 전하기</button>}
              </> : line;
            })()}
          </div></Them>
        ))}
        {typing && <Them><span className="bubble them dots" aria-label="입력 중"><i /><i /><i /></span></Them>}
        {showChips && !liveSent.length && !opened && (
          <div className="chips sugg" role="group" aria-label={turns.length ? "이어서 물어보기" : "자주 묻는 말"}>
            {suggest.map((chip) => <button key={chip.id} type="button" className="chip" onClick={() => tap(chip)}>{chip.label}</button>)}
          </div>
        )}
        <div ref={end} />
      </main>

      {!editing.length && <div ref={dock} className="dock" hidden={!!opened} style={opened ? { display: "none" } : undefined}>
        <div className="between" style={{ fontSize: 12.5, color: "var(--ink3)" }}>
          <span>{child ? <b style={{ color: "var(--ink2)" }}>{child.display_name}</b> : "아이"} · {md(date)}{kind ? ` · ${kind === "reply" ? "답장" : TYPE_LABEL[kind]}` : ""}</span>
          {kids.length > 1 && (
            <span className="row" style={{ gap: 4 }}>
              {kids.map((k) => <button key={k.id} type="button" className={`chip${k.id === child?.id ? " on" : ""}`} style={{ height: 28, padding: "0 10px", fontSize: 12 }} aria-pressed={k.id === child?.id} onClick={() => switchKid(k.id)}>{k.display_name}</button>)}
            </span>
          )}
        </div>
        <button type="button" className="btn ghost" onClick={restart}>다른 내용 새로 말하기</button>
        <form className="row" style={{ gap: 8 }} onSubmit={submit}>
          <label className="field" style={{ flex: 1, minHeight: 44, display: "flex", alignItems: "center", padding: "0 14px", background: "var(--surface)" }}>
            <input ref={input} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} placeholder={kind ? "내용을 적어 주세요" : "무엇이든 물어보세요"} aria-label="유치온 친구에게 말하기" enterKeyHint="send" />
          </label>
          {/* 누르는 순간 입력창 포커스가 빠지면 글자판이 내려가며 자리가 움직여 첫 누름이 빗나갔다(12/24 실물 폰). 포커스를 두고 보낸다 */}
          <button type="submit" className="btn primary" style={{ width: 44, padding: 0 }} disabled={!text.trim()} aria-label="보내기" onMouseDown={(e) => e.preventDefault()}>{Ic.up}</button>
        </form>
      </div>}
      {leaveOpened && (
        <>
          <div className="fixed inset-0 z-50 bg-scrim" onClick={() => setLeaveOpened(null)} />
          <div role="alertdialog" aria-modal="true" aria-label="쓰던 글 지우기" className="fixed inset-x-0 bottom-0 z-50 rounded-t-[22px] bg-raise px-4 pb-[max(34px,env(safe-area-inset-bottom))] pt-[18px] shadow-sheet">
            <div className="mx-auto w-full max-w-[648px]">
              <p className="mb-2.5 text-center text-[15px] font-semibold text-ink">쓰던 글을 지우고 나갈까요?</p>
              <div className="flex gap-2">
                <button type="button" autoFocus className="h-11 flex-1 rounded-xl bg-tint px-3.5 text-[15px] font-bold text-accent-ink" onClick={() => setLeaveOpened(null)}>계속 쓰기</button>
                <button type="button" className="h-11 flex-1 rounded-xl bg-[#B42318] px-3.5 text-[15px] font-bold text-white" onClick={() => { const run = leaveOpened; setLeaveOpened(null); run(); }}>지우고 나가기</button>
              </div>
            </div>
          </div>
        </>
      )}
    </>
  );
}

function Them({ children, appear, turnId }: { children: ReactNode; appear?: boolean; turnId?: number }) {
  return (
    <div data-turn={turnId} className={`row${appear ? " appear" : ""}`} style={{ alignItems: "flex-start", gap: 10 }}>
      <img src={BUDDY} alt="" style={{ width: 40, height: 40, flex: "none" }} />
      <div style={{ display: "flex", flexDirection: "column", gap: 8, minWidth: 0, maxWidth: "calc(100% - 50px)" }}>{children}</div>
    </div>
  );
}

const shortTitle = (t?: string | null) => (t && t.length >= 40 ? `${t.trimEnd()}…` : t ?? null);
const relLabel = (v?: string | null) => (v ? (RELATION_LABEL as Record<string, string>)[v] ?? v : v);
const hhmm = (v?: string | null) => (v ? (/^\d{2}:\d{2}/.test(v) ? v.slice(0, 5) : v) : v);

/** 이미 보낸 진행 중 요청을 작게 보여 주고, 누르면 자세한 칸과 단추를 펼친다. 선생님이 되물었거나 보호자가 답할 차례면 처음부터 펼친다. */
function CurrentRequest({ request, others, onOpen }: { request: RequestSummary; others: RequestSummary[]; onOpen: (id: string, action?: "edit" | "cancel" | "reply") => void }) {
  const detail = useQuery({ queryKey: ["request", request.id], queryFn: () => api<RequestDetail>(`/api/v1/requests/${request.id}`), refetchInterval: 15_000 });
  const r = mergeRequestDetail(request, detail.data);
  const messages = detail.data?.messages ?? [];
  let lastParentIdx = -1;
  for (let i = messages.length - 1; i >= 0; i--) {
    if (messages[i].sender_role === "parent") { lastParentIdx = i; break; }
  }
  const sent = (lastParentIdx >= 0 ? messages[lastParentIdx].body : undefined) ?? detail.data?.request.body;
  const received = [...messages.slice(lastParentIdx + 1)].reverse().find((m) => m.sender_type !== "system" && m.sender_role !== "parent" && (m.sender_type === "agent" || m.sender_role === "teacher" || m.sender_role === "director"));
  const closed = statusKind(r) === "done" || statusKind(r) === "off";
  const needsMe = needsParentAction(r);
  const urgentWait = isUrgentWaiting(r);
  const readingWait = !urgentWait && !closed && !needsMe && !CARE[r.type as Kind] && isReading(r);
  const [toggled, setToggled] = useState<{ id: string; open: boolean } | null>(null);
  const expanded = toggled?.id === request.id ? toggled.open : needsMe;
  const care = detail.data?.care;
  const canEditCare = !closed && !!care && (r.type === "medication" || r.type === "pickup") && (r.status === "received" || r.status === "assigned");
  const canConfirm = !closed && !!detail.data && r.type === "complaint" && r.status === "sent_or_booked" && !detail.data.request.parent_confirmed_at;
  const hasProposedSlots = r.type === "consultation"
    && (detail.data ? !!detail.data.consultation?.slots?.some((s) => s.status === "proposed") : r.next_action === "시간을 골라 주세요");
  const fields: [string, string | null | undefined][] = r.type === "medication"
    ? [["약", care?.medication_name], ["양", care?.medication_dose], ["시간", care?.medication_time]]
    : r.type === "pickup" ? [["오는 분", care?.pickup_name], ["관계", relLabel(care?.pickup_relation)], ["시간", hhmm(care?.pickup_time)]] : [];
  const primaryLabel = r.status === "needs_info"
    ? (hasProposedSlots ? "시간 고르기" : "이어서 말하기")
    : canConfirm
      ? "답장 확인하기"
      : received
        ? "답장과 대화 보기"
        : "보낸 요청 확인";
  const bodyText = sent || shortTitle(r.title) || "선생님께 보낸 글";
  const replyFrom = received ? (received.sender_role === "director" ? "원장님" : received.sender_type === "agent" ? "자동 안내" : "선생님") : "";
  const clampStyle = expanded ? { whiteSpace: "pre-wrap" as const, margin: 0, overflowWrap: "anywhere" as const } : { margin: 0, overflowWrap: "anywhere" as const, display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical" as const, overflow: "hidden" };
  return (
    <section className="card appear" aria-label="현재 보낸 요청" style={{ marginLeft: 50, padding: expanded ? 14 : "12px 14px", gap: expanded ? 10 : 8 }}>
      <button
        type="button"
        aria-expanded={expanded}
        onClick={() => setToggled({ id: request.id, open: !expanded })}
        style={{ display: "flex", flexDirection: "column", gap: 6, width: "100%", padding: 0, border: 0, background: "transparent", color: "inherit", font: "inherit", textAlign: "left", cursor: "pointer" }}
      >
        <div className="between" style={{ width: "100%", alignItems: "center", gap: 8 }}>
          <span className="small" style={{ fontWeight: 700, color: "var(--ink)" }}>{TYPE_LABEL[r.type] ?? r.type}</span>
          <span className="row" style={{ gap: 8, flex: "none" }}>
            <span className={`pill ${needsMe ? "now" : "gray"}`} style={needsMe ? undefined : { height: 24, padding: "0 8px" }}>{r.status_label}</span>
            <span className="small" style={{ color: "var(--now-ink)", fontWeight: 600 }}>{expanded ? "접기" : "자세히"}</span>
          </span>
        </div>
        <p style={clampStyle}>{bodyText}</p>
        {received && (
          <div style={{ width: "100%", borderTop: "1px solid var(--line)", paddingTop: 6 }}>
            <b className="small" style={{ color: "var(--now-ink)" }}>{replyFrom} {r.status === "needs_info" ? "확인 요청" : "답장"}</b>
            <p style={{ ...clampStyle, marginTop: 2 }}>{received.body}</p>
          </div>
        )}
      </button>
      {detail.isError && (
        <div className="row" style={{ gap: 8, alignItems: "center", justifyContent: "space-between" }}>
          <p className="small" role="alert" style={{ margin: 0 }}>자세한 내용을 불러오지 못했어요.</p>
          <button type="button" className="btn ghost" style={{ height: 32, padding: "0 10px", fontSize: 12.5, flex: "none" }} onClick={() => void detail.refetch?.()}>다시 불러오기</button>
        </div>
      )}
      {urgentWait && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <p className="small" style={{ margin: 0, fontWeight: 700, color: "var(--ink)" }}>급한 일이면 답을 기다리지 말고 전화해 주세요</p>
          <OrgCallCard />
        </div>
      )}
      {readingWait && (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <RequestReading />
        </div>
      )}
      {expanded && (
        <>
          {detail.isPending && <p className="small" role="status" style={{ margin: 0 }}>보낸 내용과 답장을 불러오고 있어요.</p>}
          {care && fields.length > 0 && <dl className="kv" style={{ margin: 0 }}>
            {care.care_date && <Fragment><dt>날짜</dt><dd>{md(care.care_date)}</dd></Fragment>}
            {fields.map(([label, value]) => <Fragment key={label}><dt>{label}</dt><dd>{value || "비워 둠"}</dd></Fragment>)}
          </dl>}
          <div className="row" style={{ flexWrap: "wrap", gap: 8 }}>
            <button type="button" className="btn primary" onClick={() => onOpen(request.id, r.status === "needs_info" && !hasProposedSlots ? "reply" : undefined)}>{primaryLabel}</button>
            {canEditCare && <><button type="button" className="btn ghost" onClick={() => onOpen(request.id, "edit")}>고치기</button><button type="button" className="btn ghost" onClick={() => onOpen(request.id, "cancel")}>취소하기</button></>}
            {!closed && received && r.status !== "needs_info" && <button type="button" className="btn ghost" onClick={() => onOpen(request.id, "reply")}>답장하기</button>}
          </div>
        </>
      )}
      {others.length > 0 && <details><summary className="small" style={{ cursor: "pointer" }}>진행 중인 다른 요청 {others.length}건</summary>
        <div style={{ display: "grid", gap: 6, marginTop: 8 }}>{others.map((item) => <button key={item.id} type="button" className="btn ghost" style={{ height: "auto", minHeight: 44, padding: "10px 14px", lineHeight: 1.4, justifyContent: "space-between", textAlign: "left", gap: 8, overflowWrap: "anywhere" }} onClick={() => onOpen(item.id)}><span style={{ minWidth: 0, overflowWrap: "anywhere" }}>{TYPE_LABEL[item.type] ?? item.type} · {shortTitle(item.title) ?? "보낸 글"}</span><span style={{ flex: "none" }}>{item.status_label}</span></button>)}</div>
      </details>}
    </section>
  );
}

/** 귀가 시간을 어떻게 읽었는지 보내기 전에 보여 준다(4:30이 새벽으로 가지 않았는지 보호자가 확인) */
function TimeRead({ raw }: { raw: string }) {
  const t = toHHMM(raw);
  if (!t) return <p className="small" style={{ margin: "4px 0 0" }}>16:30처럼 적어 주세요</p>;
  const [h, mi] = t.split(":").map(Number);
  return <p className="small" style={{ margin: "4px 0 0" }}>{h < 12 ? "오전" : "오후"} {h % 12 || 12}시{mi ? ` ${mi}분으로` : "로"} 보내요</p>;
}
/** 글에 적힌 날 가운데 빠진 날을 알린다 */
function Skipped({ closed, more }: { closed: string[]; more?: boolean }) {
  return <>
    {closed.length > 0 && <p className="small" style={{ margin: "4px 0 0" }}>{spans(closed)}은 원이 쉬는 날이라 뺐어요. 다른 날도 필요하면 보낼 말에 날짜를 적어 주세요.</p>}
    {more && <p className="small" style={{ margin: "4px 0 0" }}>한 번에 31일 뒤까지 전할 수 있어요. 그 뒤는 가까워지면 다시 적어 주세요.</p>}
  </>;
}
/** 서버가 칸마다 적어 준 까닭("먹일 양이 0 이하예요…"). 형식 검사의 영어 안내와 뭉뚱그린 문장은 쓰지 않는다 */
const serverWhy = (e: ApiError) => {
  const fields = (e.details as { fields?: { problem?: string }[] } | undefined)?.fields ?? [];
  return fields.flatMap(({ problem = "" }) => (problem.startsWith("Value error, ") && /[가-힣]/.test(problem) ? [problem.slice(13)] : []))[0];
};
const NO_DAY = "언제 할 일인지 날짜를 골라 주세요.", NO_WHO = "누가 오시는지 골라 주세요.";
/** P12 '보내기 전에 확인해 주세요' */
function Draft({ kind: first, body: firstBody, date, dates: firstDates, closed: firstClosed, more: firstMore, unclear, fill, typed: firstTyped, meds: firstMeds, question, keep, onCare, parsed, prev, note, childId, childName, others = [], onCancel, onSent }: Omit<DraftTurn, "prev"> & { onCare: (v: PendingCare) => void; prev?: string | null; note?: DailyNote; childId?: string; childName?: string; others?: string[]; onCancel: () => void; onSent: (sent: Sent, urgent?: boolean) => void }) {
  const create = useCreateRequest();
  const reply = useNoteReply(note?.id);
  const kind = first;
  const [body, setBody] = useState(firstBody);
  const edited = body.trim() !== firstBody.trim();
  const [typed, setTyped] = useState<CareInput>(firstTyped ?? {});
  /* 할 날. 카드에 보이는 그대로 접수한다. readOf는 이 날을 읽은 글이다. 카드에서 글을 고쳤으면 보내기를 누를 때 AI가 읽고 다시 보여 준다 */
  const [when, setWhen] = useState<When>({ date, dates: firstDates, closed: firstClosed, more: firstMore, unclear });
  const [readOf, setReadOf] = useState(parsed || unclear || (CARE[first] && date !== undefined) ? firstBody.trim() : null);
  /* 보호자가 직접 고른 날. AI가 바꾸지 않는다 */
  const [mine, setMine] = useState<string | null>(null);
  const [late, setLate] = useState<CareInput>(); /* 보내기를 누를 때 AI가 글에서 읽은 칸. 한 번 더 확인받을 때 같이 보여 준다 */
  const [sure, setSure] = useState<string | null>(null); /* 글의 관계와 등록된 분이 달라 물은 것에 보호자가 답했다 */
  /* 글에 적힌 약이 둘 이상이면 약마다 하나씩 전한다. 하나만 남으면 보통 칸으로 돌아간다 */
  const [meds, setMeds] = useState<Med[]>((firstMeds?.length ?? 0) > 1 ? firstMeds! : []);
  const [medsMine, setMedsMine] = useState(false); /* 보호자가 약을 고치거나 뺐다. 같은 글에서 다시 읽은 것으로 덮지 않는다 */
  const [reading, setReading] = useState(false);
  const [readUrgent, setReadUrgent] = useState(false);
  const alive = useRef(true);
  const shown = useRef(""); /* 지금 카드에 적힌 것. 날을 읽는 몇 초 사이 고쳤는지 볼 때만 쓴다 */
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  /* 여러 날은 눌러서 뺀다. 하루는 남긴다. 뺐으면 보호자가 고른 날이라 글을 고쳐도 그대로 두고 확인만 부탁한다 */
  const [dropped, setDropped] = useState<string[]>([]);
  const dates = when.dates ?? [], closed = when.closed ?? [];
  const days = mine ? [mine] : daysOf(when).filter((d) => !dropped.includes(d));
  const drop = (d: string) => setDropped((x) => (x.includes(d) ? x.filter((v) => v !== d) : days.length > 1 ? [...x, d] : x));
  /* "1월 4일 점심 먹은 뒤"처럼 시간 칸에 직접 쓴 날도 같이 읽는다. 눌러 넣은 값에는 날이 없다 */
  const time = kind === "medication" ? typed.medication_time?.trim() ?? "" : "";
  const saying = [body.trim(), time && !body.includes(time) && !QUICK.medication_time?.includes(time) ? time : ""].filter(Boolean).join(" · ");
  const byHand = !!mine || dropped.length > 0;
  const many = kind === "medication" && meds.length > 1;
  /* 날짜를 골랐는지와 글을 읽었는지는 별개다. 고른 날은 지키고 약·인계자를 확인한다. */
  const read = readOf === saying || !saying;
  const together = CARE[kind] ? others.filter((name) => body.includes(name)) : [];
  /* 같은 아이·같은 날 이미 보낸 투약(돌려보냄·취소 빼고). 다른 약일 수 있어 알리기만 하고 막지 않는다 */
  const reqs = useMyRequests().data?.items ?? [];
  /* 아직 글을 읽지 않았으면 같은 날이라고 단정하지 않고 오늘 투약이 있다는 사실만 알린다(다른 날 부탁일 수 있어 고치라고 하지 않는다) */
  const sameDay = kind === "medication" ? reqs.filter((r) => r.type === "medication" && r.child_id === childId && (read ? days : [kstDate(0)]).includes(r.care_date ?? "") && statusKind(r) !== "off") : [];
  /* 보호자가 한 말에 관계·시간이 있으면 케어 칸에 미리 채운다("할머니가 4시 반쯤 데리러 가요" → 관계 할머니, 시간 16:30). 고칠 수 있다.
     귀가 시간은 서버가 받는 16:30 꼴로, 투약 시간은 자유 글이라 쓴 말 그대로("오후 2시") 넣는다 */
  /* 글에 시간 말이 있는데 다 읽지 못했으면("3시에서 4시 사이") 칸을 비워 두고 몇 시인지 묻는다 */
  const said = findTime(body);
  const unread = first === "pickup" && said !== undefined && !(said && toHHMM(said));
  /* 미리 채운 칸은 지금 보낼 말에서 읽는다. 글을 고치면 고친 글에 그대로 없는 값은 빠지고(서버가 고친 글에서 다시 읽는다), 보호자가 칸에 직접 쓴 값은 그대로 둔다 */
  const quotedCare = (told?: CareInput): CareInput => Object.fromEntries(Object.entries(told ?? {}).filter(([k, v]) => v && (k === "pickup_method" || quoted(v, body)))) as CareInput;
  /* 렌더와 읽은 직후의 검사가 같은 투영을 쓴다. 사람이 고친 칸은 항상 마지막에 겹친다. */
  const careFrom = (told?: CareInput): CareInput => {
    const c = quotedCare(told);
    if (first === "pickup") {
      /* 낱말 대역은 AI가 읽지 못했을 때만. "엄마 친구가"를 엄마로 채우면 등록된 분으로 넘어가서, 오는 분으로 바로 쓴 말("엄마가")이 하나일 때만 채운다 */
      const rel = told ? [] : ["할머니", "할아버지", "엄마", "아빠", "이모", "고모", "삼촌"].filter((w) => new RegExp(`(^|\\s)${w}(가|이|께서)`).test(body));
      if (rel.length === 1 && c.pickup_method !== "bus") c.pickup_relation = rel[0];
      const t = said ? toHHMM(said) : null;
      if (t) c.pickup_time = t;
    }
    if (first === "medication" && said && !c.medication_time) c.medication_time = said;
    /* 앞 카드 값은 새 글과 섞여도 되는 것만 잇는다. 사람이 바뀌면 앞사람의 이름·관계·등록 번호를, 시간을 다시 말했으면 앞 시간을, 새 약 값이 있으면 앞 약을 모두 뺀다 */
    const old: CareInput = first === "medication" && Object.values(c).some(Boolean) ? {} : { ...keep };
    if (c.pickup_name || c.pickup_relation || (c.pickup_method === "bus" && typed.pickup_method !== "person")) { delete old.pickup_name; delete old.pickup_relation; delete old.pickup_guardian_id; }
    if (unread) delete old.pickup_time;
    const merged: CareInput = { ...old, ...c, ...typed };
    if (merged.pickup_method === "bus") { delete merged.pickup_name; delete merged.pickup_relation; delete merged.pickup_guardian_id; }
    return merged;
  };
  const care: CareInput = useMemo(() => careFrom(late ?? fill), [body, fill, first, keep, late, said, typed, unread]);
  const isBus = kind === "pickup" && care.pickup_method === "bus";
  const busInfo = useQuery({
    queryKey: ["pickup-bus", childId],
    enabled: isBus && !!childId,
    queryFn: () => api<{ outbound_bus_assigned?: boolean | null; outbound_bus_stop_name?: string | null }>(`/api/v1/children/${childId}/pickup-guardians`),
  });
  shown.current = JSON.stringify([kind, saying, mine, dropped, care, meds]);
  const changeMeds = (next: Med[]) => {
    setMedsMine(true); setErr("");
    if (next.length > 1) return setMeds(next);
    setMeds([]); setTyped((t) => ({ ...t, medication_name: "", medication_dose: "", medication_time: "", ...next[0] }));
  };
  useEffect(() => { onCare({ childId, kind, body, dates: CARE[kind] ? days : when.date ? [when.date] : [], care, meds: many ? meds : undefined }); }, [childId, kind, body, days.join(), when.date, care, many, meds, onCare]);
  /* 누르거나 쓴 칸은 미리 채운 값과 같아도 보호자가 정한 값으로 남긴다. 오는 분의 이름과 등록 번호는 늘 같이 바뀐다(이름은 비고 번호만 숨어서 가지 않게) */
  const setCare = (v: CareInput) => setTyped((t) => ({ ...t, ...v }));
  /* 상담 방식: 선택 기능(화상)이 켜져 있을 때만 고르고, 보호자가 누른 방식만 보낸다. 글에서 짐작해 미리 고르지 않는다 */
  const [mode, setMode] = useState<"in_person" | "video" | null>(null);
  const pickMode = kind === "consultation" && SHOW_OPTIONAL_FEATURES;
  const [pastOk, setPastOk] = useState<string | null>(null);
  const people = guardianChips(usePickupGuardians(kind === "pickup" ? childId : undefined).data ?? []);
  /* 등록된 분을 고르면 서버는 등록된 관계로 접수한다. 카드에 적힌 관계와 다르면 누가 오시는지 물어서, 보내기 전에 본 사람이 그대로 가게 한다 */
  const personFrom = (values: CareInput, told?: CareInput) => {
    const picked = people.find((p) => p.id === values.pickup_guardian_id);
    const source = quotedCare(told);
    const named = source.pickup_name?.trim() ?? "", relation = source.pickup_relation?.trim() ?? "";
    const cardRelation = values.pickup_relation?.trim() ?? "";
    const wrote = picked && cardRelation && cardRelation !== picked.rel && relation === picked.rel ? cardRelation : relation || cardRelation;
    const conflict = kind === "pickup" && !!picked && (!!named && named !== picked.name || !!wrote && wrote !== picked.rel || !!cardRelation && cardRelation !== picked.rel);
    const key = JSON.stringify([picked?.id, named, relation, cardRelation]);
    return { picked, named, wrote, conflict, key,
      candidates: people.filter((p) => named ? p.name === named && (!wrote || p.rel === wrote) : p.rel === wrote) };
  };
  const person = personFrom(care, late ?? fill);
  const { picked, named, wrote, candidates: wroteWho } = person;
  const clash = person.conflict && sure !== person.key;
  const whoDone = () => setErr((e) => e.split("\n").filter((l) => l !== NO_WHO).join("\n"));
  const pickWho = (p: (typeof people)[number], keepRel: boolean) => { setSure(null); whoDone(); setCare({ pickup_name: p.name, pickup_guardian_id: p.id, ...(keepRel ? { pickup_relation: wrote } : { pickup_relation: p.rel }) }); };
  const confirmWho = (p: (typeof people)[number]) => {
    const confirmed = { ...care, pickup_name: p.name, pickup_guardian_id: p.id, pickup_relation: p.rel };
    pickWho(p, false); setSure(personFrom(confirmed, late ?? fill).key);
  };
  /* 등록된 분을 풀면 그분을 골라 채운 관계도 같이 뺀다. 다른 사람에게 붙지 않게 */
  const dropWho = (v: CareInput) => { setSure(null); whoDone(); setTyped(({ pickup_relation: r, ...t }) => ({ ...t, ...(r !== undefined && r !== picked?.rel ? { pickup_relation: r } : {}), pickup_guardian_id: undefined, ...v })); };
  const [err, setErr] = useState("");
  const busy = create.isPending || reply.isPending || reading;
  const fail = (e: unknown) => setErr(e instanceof ApiError && e.status === 403 ? "먼저 필수 동의가 필요해요. 전체 › 보호자 동의 내역에서 확인해 주세요." : e instanceof ApiError && e.status === 422 ? serverWhy(e) ?? (body.trim().length > 2000 ? "글이 너무 길어요. 2000자 안으로 줄여 주세요." : "적은 내용 중 맞지 않는 칸이 있어요. 약·시간 칸을 확인해 주세요.") : "보내지 못했어요. 내용은 그대로 두었어요. 다시 눌러 주세요.");

  const send = async () => {
    setErr("");
    if (kind === "reply") {
      if (!note) return setErr("답장할 알림장을 찾지 못했어요.");
      return reply.mutate(body.trim(), { onSuccess: (r) => onSent({ id: r.request_id, type: "inquiry", text: body.trim(), dates: [] }), onError: fail });
    }
    if (!childId) return setErr("아이 정보를 불러오지 못했어요. 잠시 뒤 다시 눌러 주세요.");
    const allowed = [...(CARE[kind] ?? []).map((f) => f.key), ...(kind === "pickup" ? ["pickup_guardian_id", "pickup_method"] : [])];
    const fieldsOf = (value: CareInput): Record<string, string> => Object.fromEntries(allowed.flatMap((k) => {
      if (value.pickup_method === "bus" && (k === "pickup_guardian_id" || k === "pickup_name" || k === "pickup_relation")) return [];
      const v = value[k as keyof CareInput]?.trim(); return v ? [[k, v]] : [];
    }));
    const visibleCard = (value: CareInput, list: Med[], dates: string[], w: When) => JSON.stringify({
      dates, fields: list.length > 1 ? null : fieldsOf(value), meds: list.length > 1 ? list.map(medOf) : [], closed: w.closed ?? [], more: !!w.more,
    });
    const before = visibleCard(care, many ? meds : [], days, when);
    const asks: string[] = [];
    let now = days, list = many ? meds : [], currentCare = care, currentWhen = when, told = late ?? fill, urgent = readUrgent;

    // 1. 글을 읽는다. 날짜를 직접 골랐어도 글에서 읽는 인계자·약 칸은 확인한다.
    if ((kind === "medication" || kind === "pickup") && !read) {
      setReading(true);
      const asked = shown.current;
      const got = await readDays(childId, kind, saying);
      if (!alive.current) return;
      setReading(false);
      if (shown.current !== asked) return setErr("그사이 고친 내용이 있어요. 확인하고 다시 눌러 주세요.");
      setReadOf(saying);
      const next = got?.when ?? { unclear: true };
      if (!byHand) { currentWhen = next; now = daysOf(next); setWhen(next); }
      if (got) {
        told = got.care ?? {};
        currentCare = careFrom(told); setLate(told);
        urgent = readUrgent || !!got.urgent; setReadUrgent(urgent);
      } else {
        // 못 읽은 것은 새 빈 칸이 아니다. 지금 보이는 값은 보존하고 실패를 분명히 알린다.
        asks.push("글을 읽지 못했어요. 날짜와 칸이 맞는지 확인하고 보내 주세요.");
      }
      if (kind === "medication" && got && !medsMine) {
        list = (got.meds ?? []).map((m) => ({ ...m, medication_time: m.medication_time ?? typed.medication_time }));
        setMeds(list);
        if (list.length > 1 && list.length !== meds.length) asks.push(`글에 약이 ${list.length}개 있어서 따로 전할게요. 맞으면 보내 주세요.`);
        else if (many && list.length < 2) asks.push("고친 글에서 약을 다시 읽었어요. 맞으면 보내 주세요.");
      }
      if (many && !got) asks.push("고친 글을 읽지 못했어요. 약이 맞는지 보고 다시 눌러 주세요.");
      if (!byHand && now.join() !== days.join()) asks.push(!got ? `글에서 날짜를 읽지 못했어요. ${NO_DAY}` : changedLine(next) ?? NO_DAY);
    }

    // 2. 카드에 실제로 보일 값 가운데 무엇이 바뀌었나 비교한다.
    const changed = before !== visibleCard(currentCare, list, now, currentWhen);
    const fields = fieldsOf(currentCare);
    const currentPerson = personFrom(currentCare, told);

    // 3. 읽은 뒤의 날짜·칸·약으로 되물을 것을 한 번에 모은다.
    if (kind === "pickup" && currentCare.pickup_method === "bus" && typed.pickup_method !== "bus") asks.push("통학버스 하원이 맞는지 하원 방법에서 직접 눌러 확인해 주세요.");
    if (urgent && !readUrgent) asks.push("급한 일이면 답을 기다리지 말고 바로 전화해 주세요.");
    if (list.length > 1 && (list.length > 5 || list.length * now.length > 60)) asks.push("한 번에 약 5개, 모두 60번까지 전할 수 있어요. 나눠서 보내 주세요.");
    if (list.length > 1) list.forEach((m, i) => { if (!m.medication_name?.trim()) asks.push(`${i + 1}번째 약 이름을 적어 주세요.`); });
    if (CARE[kind] && !now.length && !asks.some((line) => line.includes(NO_DAY))) asks.push(NO_DAY);
    if (currentPerson.conflict && sure !== currentPerson.key) asks.push(NO_WHO);
    if (fields.pickup_time) {
      const t = toHHMM(fields.pickup_time);
      if (!t) asks.push("하원 시간은 16:30처럼 적어 주세요.");
      else if (now.includes(kstDate(0)) && (clockMinutes(t) ?? 24 * 60) < kstMinutes() && pastOk !== t) { setPastOk(t); asks.push(`${t}은 벌써 지난 시각이에요. 맞으면 한 번 더 눌러 주세요. 아니면 시간을 고쳐 주세요.`); }
      if (t) fields.pickup_time = t;
    }
    if (asks.length || changed) return setErr([...new Set(asks)].join("\n") || "글을 다시 읽었어요. 칸을 확인하고 보내 주세요.");

    // 4. 카드가 그대로이고 물을 것도 없으면 읽은 바로 그 값으로 보낸다.
    const text = body.trim() || (currentCare.pickup_method === "bus" ? ["통학버스", fields.pickup_time].filter(Boolean).join(" · ") : (CARE[kind] ?? []).map((f) => fields[f.key]).filter(Boolean).join(" · "));
    if (!text) return setErr(kind === "medication" ? "약 이름이나 보낼 말을 적어 주세요." : "오는 분이나 보낼 말을 적어 주세요.");
    const day = !CARE[kind] ? {} : now.length > 1 ? { care_dates: now } : { care_date: now[0] };
    create.mutate({ type: kind, body: text, child_id: childId, previous_request_id: prev ?? null, ...(list.length > 1 ? { medications: list.map((m) => medOf(m)!) } : fields), ...day, ...(pickMode && mode ? { consult_mode: mode } : {}) }, { onSuccess: (r) => onSent({ id: r.request.id, type: kind, text, dates: CARE[kind] ? now : [] }, urgent), onError: fail });
  };

  return (
    <section className="card appear" style={{ gap: 10, marginLeft: 50 }} aria-label="보내기 전에 확인">
      <h3>보내기 전에 확인해 주세요</h3>
      {readUrgent && <OrgCallCard />}
      <dl className="kv">
        <dt>아이</dt><dd>{childName ?? "—"}
          {/* 서버가 글을 읽어 같은 부탁인 형제에게도 따로 만든다. 카드에 한 아이만 보여 다른 아이가 빠진 줄 알지 않게 알린다 */}
          {together.length > 0 && <p className="small" style={{ margin: "4px 0 0" }}>{together.join(", ")}도 같은 부탁이면 따로 만들어 함께 보내요</p>}
        </dd>
        {CARE[kind] && dates.length > 0 && !mine ? <><dt>날짜</dt><dd>
            <span className="qchips" style={{ marginTop: 0 }} role="group" aria-label="전할 날짜">
              {dates.map((d) => <button key={d} type="button" className={`chip${days.includes(d) ? " on" : ""}`} aria-pressed={days.includes(d)} onClick={() => drop(d)}>{dayFull(d)}</button>)}
            </span>
            <p className="small" style={{ margin: "4px 0 0" }}>고른 날마다 하나씩 전해요. 필요 없는 날은 눌러서 빼 주세요.</p>
            {edited && dropped.length > 0 && <p className="small" style={{ margin: "4px 0 0" }}>글을 고쳤으면 날짜도 맞는지 봐 주세요.</p>}
            <Skipped closed={closed} more={when.more} /><ClosedNote days={days} /></dd></>
          : CARE[kind] ? <><dt>날짜</dt><dd>
            {!days.length && <p style={{ margin: "0 0 6px" }}>언제 할 일인가요?</p>}
            <DayPick value={days[0] ?? null} onPick={(d) => { setMine(d); setErr(""); }} />
            {!mine && !days.length && closed.length > 0 ? <p className="small" style={{ margin: "4px 0 0" }}>{spans(closed)}은 원이 쉬는 날이에요. 다른 날을 골라 주세요.</p> : !mine && <Skipped closed={closed} more={when.more} />}
            {days.length > 0 && !closed.length && <p className="small" style={{ margin: "4px 0 0" }}>{mine && edited ? "글을 고쳤으면 날짜도 맞는지 봐 주세요." : `이날 하루만 전해요.${mine ? "" : " 여러 날이면 보낼 말에 “3일간”처럼 적어 주세요."}`}</p>}
            <ClosedNote days={days} /></dd></>
          : when.date && !edited && <><dt>날짜</dt><dd>{dayName(when.date)}</dd></>}
        {pickMode && <><dt>방식</dt><dd>
          <span className="qchips" role="group" aria-label="상담 방식 고르기">
            {([["in_person", "대면"], ["video", "화상"]] as const).map(([v, t]) => <button key={v} type="button" className={`chip${mode === v ? " on" : ""}`} aria-pressed={mode === v} onClick={() => setMode(v)}>{t}</button>)}
          </span>
          {!mode && <p className="small" style={{ margin: "4px 0 0" }}>고르지 않으면 대면으로 신청해요</p>}
        </dd></>}
        {kind === "pickup" && <><dt>하원 방법</dt><dd>
          <span className="qchips" style={{ marginTop: 0 }} role="group" aria-label="하원 방법 고르기">
            <button type="button" className={`chip${!isBus ? " on" : ""}`} aria-pressed={!isBus} onClick={() => setCare({ pickup_method: "person" })}>직접 하원</button>
            <button type="button" className={`chip${isBus ? " on" : ""}`} aria-pressed={isBus} onClick={() => dropWho({ pickup_method: "bus", pickup_name: undefined, pickup_relation: undefined })}>통학버스</button>
          </span>
          {isBus && typed.pickup_method !== "bus" && <p className="small" role="status" style={{ margin: "4px 0 0", color: "var(--danger)" }}>글에서 통학버스로 읽었어요. 통학버스가 맞으면 위 단추를 눌러 확인해 주세요.</p>}
          {isBus && busInfo.isSuccess && busInfo.data?.outbound_bus_assigned === false && <p className="small" role="status" style={{ margin: "4px 0 0", color: "var(--danger)" }}>하원 통학버스 배정이 등록돼 있지 않아요. 선생님이 먼저 확인해요.</p>}
          {isBus && busInfo.isSuccess && busInfo.data?.outbound_bus_assigned === true && busInfo.data.outbound_bus_stop_name && <p className="small" style={{ margin: "4px 0 0" }}>배정 정류장: {busInfo.data.outbound_bus_stop_name}</p>}
        </dd></>}
        {many && <><dt>약</dt><dd><Meds meds={meds} fields={CARE.medication!} days={days.length} onChange={changeMeds} /></dd></>}
        {!many && CARE[kind]?.filter((f) => !(isBus && (f.key === "pickup_name" || f.key === "pickup_relation"))).map((f) => {
          const who = f.key === "pickup_name"; /* 등록된 분은 누른 단추의 번호로만 정한다. 이름을 적거나 고치면 직접 쓴 이름이다 */
          const quick: { id: string; label: string; on: boolean; pick: () => void }[] = who
            ? people.map((p) => ({ id: p.id, label: p.label, on: care.pickup_guardian_id === p.id, pick: () => (care.pickup_guardian_id === p.id ? dropWho({ pickup_name: "" }) : pickWho(p, !!wrote && wrote !== picked?.rel)) }))
            : (QUICK[f.key] ?? []).map((v) => ({ id: v, label: v, on: care[f.key] === v, pick: () => setCare({ [f.key]: care[f.key] === v ? "" : v }) }));
          return (
            <Fragment key={f.key}><dt>{f.label}</dt><dd>
              <input value={care[f.key] ?? ""} onChange={(e) => (who ? dropWho({ pickup_name: e.target.value }) : setCare({ [f.key]: e.target.value }))} placeholder={f.key === "pickup_relation" && picked?.rel ? `${picked.rel} (등록된 관계)` : f.ph} aria-label={f.label} style={{ width: "100%", font: "inherit", fontWeight: 600, border: 0, borderBottom: "1px solid var(--line)", background: "transparent", color: "var(--ink)", padding: "2px 0" }} />
              {f.key === "pickup_time" && (care.pickup_time?.trim() ? <TimeRead raw={care.pickup_time} /> : unread && <p className="small" style={{ margin: "4px 0 0" }}>몇 시인지 적어 주세요</p>)}
              {/* 직접 적은 이름이나 글에서 읽은 이름·관계("엄마 친구가"의 엄마)로는 등록된 분으로 보지 않는다. 이름을 눌렀을 때만 pickup_guardian_id를 보낸다 */}
              {who && people.length > 0 && !care.pickup_guardian_id && <p className="small" style={{ margin: "4px 0 0" }}>등록된 보호자가 오시면 이름을 눌러 주세요</p>}
              {quick.length > 0 && (
                <span className="qchips" role="group" aria-label={`${f.label} 고르기`}>
                  {quick.map((q) => (
                    <button key={q.id} type="button" className={`chip${q.on ? " on" : ""}`} aria-pressed={q.on} onClick={q.pick}>{q.label}</button>
                  ))}
                </span>
              )}
              {f.key === "pickup_relation" && clash && picked && <div role="group" aria-label="누가 오시나요">
                <p role="status" style={{ margin: "8px 0 4px" }}>{picked.name}님은 {picked.rel}{ro(picked.rel)} 등록돼 있어요. 누가 오시나요?</p>
                <span className="qchips" style={{ marginTop: 0 }}>
                  <button type="button" className="chip" onClick={() => { if (wroteWho.length === 1) confirmWho(wroteWho[0]); else dropWho({ pickup_name: named, pickup_relation: wrote }); }}>{wroteWho.length === 1 ? wroteWho[0].label : [named, wrote].filter(Boolean).join(" · ")}</button>
                  <button type="button" className="chip" onClick={() => { confirmWho(picked); }}>{picked.label}</button>
                </span>
              </div>}
            </dd></Fragment>
          );
        })}
        {question && !edited && CARE[kind] && <><dt>질문</dt><dd>글에 적은 질문은 문의로 따로 남겨요</dd></>}
        <dt>보낼 말</dt>
        <dd><textarea value={body} onChange={(e) => setBody(e.target.value)} rows={2} maxLength={2000} aria-label="선생님께 보낼 말" style={{ width: "100%", font: "inherit", fontWeight: 600, border: 0, borderBottom: "1px solid var(--line)", background: "transparent", color: "var(--ink)", resize: "vertical", padding: "2px 0" }} /></dd>
      </dl>
      {kind === "medication" && !many && !care.medication_dose?.trim() && <p className="small" role="status" style={{ margin: 0 }}>양은 약 봉투에 적힌 대로 다시 적어 주세요.</p>}
      <p className="small" style={{ margin: 0 }}>{kind === "medication" ? "선생님이 확인한 뒤 먹여요. 먹이면 완료 알림이 와요." : CARE[kind] ? "빈칸은 선생님이 다시 물어봐요." : "선생님이 확인하고 답해 드려요."}</p>
      {/* 보내는 동안에는 방금 보낸 이 요청이 목록에 들어와도 "이미 보냈어요"라고 하지 않는다 */}
      {!busy && sameDay.length > 0 && <p className="small" role="status" style={{ margin: 0 }}>{read ? `같은 날 투약 요청을 이미 보냈어요.${sameDay.some(isOpen) ? " 바꾸려면 보낸 요청에서 고쳐 주세요." : ""}` : "오늘 투약 요청이 이미 있어요."}</p>}
      {err && <p className="err" role="alert" style={{ whiteSpace: "pre-line" }}>{err}</p>}
      <div className="row">
        <button type="button" className="btn ghost" style={{ flex: 1 }} disabled={busy} onClick={onCancel}>취소하기</button>
        <button type="button" className="btn primary" style={{ flex: 2, whiteSpace: "nowrap" }} disabled={busy || (!body.trim() && !isBus && !(CARE[kind] ?? []).some((f) => String(care[f.key] ?? "").trim()))} onClick={() => void send()}>{reading ? "날짜 확인하는 중" : busy ? "보내는 중" : "보내기"}</button>
      </div>
    </section>
  );
}
