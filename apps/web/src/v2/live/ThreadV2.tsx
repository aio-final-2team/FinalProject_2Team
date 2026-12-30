import { AGENT } from "@/domain/agentNames";
import type { Cancellation } from "@/api/requests";
import { Fragment, lazy, Suspense, useEffect, useRef, useState } from "react";
import { useSession } from "@/app/session";
import { dropDraft, dropEvidenceDraft, keepDraft, keepEvidenceDraft, readDraft, readEvidenceDraft, type EvidenceDraft } from "@/lib/draft";
import { allowDraftLeave } from "@/lib/draftGuard";
import { Link, Navigate, useLocation, useNavigate, useParams } from "react-router";
import { useAiAnswered, useRequest } from "@/api/requests";
import { useCardsOf, useFollowups, useMyConsultation, useReviewList, useStaffReviews, type ReviewAction, type StaffReview } from "@/api/reviews";
import { ACTION, STAYS } from "./ReviewsV2";
import { reasonText } from "@/features/reviews/ReviewsPage";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { actionLabel, directorSpoke } from "@/api/cards";
import { ApiError, api } from "@/api/client";
import { MIXED, allNames, draftReasons, editOnly, inboxReply, mixedNames, replyCard, reviewActions, togetherLine } from "./cardState";
import { Back, Chev } from "./Icons";
import { EvidenceChips, type Evidence } from "./media";
import { Facts, OnCard, OnSay, Fail, LoadFail, Who } from "./OnState";
import { useLatest } from "./keepScroll";
import { hm, mdText } from "./when";
import { useToast } from "@/components/Toast";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { REASON_LABEL, useRuleDecision } from "@/api/memory";
import { MoreMenu, ReasonSheet, dayText, submitAction, type ActionBody, type SheetKind } from "./ThreadActions";

const ReplyPhotos = lazy(() => import("./ReplyPhotos"));

/**
 * 받은함 글 한 건(v2). 데이터는 카드 상세 API 그대로(card.draft.text·check_result·evidence·messages·timeline).
 * 12/22 성주: 캔버스 V2T13 구성. 보호자 글(말풍선) → 온 줄(한 일·근거·확인할 것·할 일) → AI가 한 과정(접기) → 아래 입력창(AI 초안이 채워져 있고 바로 고쳐 보냄).
 * 보내기는 선생님이 눌러야만 간다(승인 대상은 자동 발송하지 않음).
 * 12/21: ?from=ai(확인을 기다리는 일에서 옴, 12/22 홈으로 옮김)면 뒤로 가기는 그 목록, 맨 위 한 줄은 AI가 넘긴 이유. 검토 확인 버튼은 목록에만 둔다.
 * 12/21: 상담 시간 후보(parent_choices)가 있으면 답장 대신 시간을 골라 확정한다(POST /cards/{id}/bookings, 팀 받은함과 같은 동작).
 */
type Detail = {
  card: { id: string; kind?: string; status: string; version: number; summary: string; draft: { text?: string; risk_reason?: string; teacher_note?: string; no_evidence?: boolean; partial?: boolean; conflict?: boolean }; check_result: { passed?: boolean; issues?: { field: string; problem: string }[] } | null; assignee?: { id: string; display_name: string; role?: "teacher" | "director" } | null; my_turn?: boolean; after_booking?: boolean; passed_over?: boolean; next_card_id?: string | null };
  request: { id?: string; type: string; status?: string; child_id?: string | null; classroom_id?: string; child_name: string; risk_level?: string | null; risk_category?: string | null; created_at?: string; parent_confirmed_at?: string | null; hold_until?: string | null; source_note?: { note_id: string; note_date: string } | null } | null;
  warnings?: string[];
  messages: { id: number; sender_type: string; sender_label?: string | null; sender_role?: string | null; body: string; created_at: string }[];
  evidence: Evidence[];
  director_instruction?: { text: string } | null;
  escalation_note?: { text: string; by: { display_name: string }; at: string } | null;
  parent_choices?: { slot_id: number; period: { start: string; end: string }; room: string }[];
  cancellations?: Cancellation[];
  parent_wish?: { text: string; at: string } | null;
  previous_request?: { id: string; type: string; body: string; created_at: string; cancellations: Cancellation[] } | null;
  /** 보호자가 신청 때 고른 방식. 확정하면 서버가 이 방식으로 잡는다(고르지 않았으면 대면) */
  requested_mode?: "in_person" | "video" | null;
  timeline: { id: number; action: string; card_id?: string | null; agent_name?: string | null; actor_type: string; detail?: { review_action?: string; code?: string; hold_id?: string; handoff_reason?: string; ask_closed?: "withdrawn" | "changed"; cancelled_by?: "teacher" | "parent"; rescheduled?: boolean } | null; created_at: string }[]; // API EventView
  rule?: { id: string; reason_code: string; rule_text: string; status: string } | null;
};
const KIND: Record<string, string> = { inquiry: "문의", consult: "상담", consultation: "상담", complaint: "민원", medication: "투약", pickup: "하원" };
const STEP: Record<string, string> = { created: "보호자 글 받음", classified: "유치온 AI가 종류를 나눔", drafted: `${AGENT.reply}가 원 자료로 초안 작성`, checked: "초안의 날짜, 대상, 출처 검사", approved: "선생님 승인", sent: "보호자에게 보냄" };
type Step = Detail["timeline"][number];
/* 아직 이어 가지 않은 부탁을 보호자가 새 글에서 거두거나 바꾸면 검토 목록에서 빠진다. 왜 빠졌는지 여기서 보인다 */
const CLOSED = { withdrawn: "보호자가 거둔 부탁을 닫음", changed: "보호자가 바꾼 부탁을 닫음" };
/* created는 보호자 글이 온 때와 카드를 만든 때 둘 다 온다. 카드가 붙어 있으면 받은함에 올린 것이다 */
/* 서버는 보호자가 상담 시간을 고른 것도, 선생님이 검토를 남긴 것도 checked로 적는다. 누가 했는지로 가른다 */
const chose = (t: Step) => t.action === "checked" && t.actor_type === "user" && !t.detail?.review_action;
/* 초안 검사는 checker가 남긴 것뿐이다(서버 진행 알림과 같은 기준). 시스템이 남긴 checked는 넘김, 처리 기록이라 검사라고 쓰지 않는다 */
const stepText = (t: Step) => t.action === "held" && t.actor_type === "agent" ? "AI가 선생님 확인을 부탁함" : t.action === "checked" && t.actor_type === "user" ? (chose(t) ? "보호자가 상담 시간을 고름" : "선생님이 검토를 남김") : t.action === "checked" && t.agent_name !== "checker" ? (t.detail?.ask_closed ? CLOSED[t.detail.ask_closed] : t.detail?.handoff_reason ? "선생님 확인으로 넘김" : "처리 기록") : t.action === "created" && t.card_id ? "받은함에 올림" : STEP[t.action] ?? actionLabel(t.action, t.detail);
/** 답장 칸은 글 길이만큼 늘어난다(스크롤 대신 전부 보이게) */
const CHECK_DRAFT = "답장 초안을 확인하고 보내 주세요";
const sentDone0 = (st: string) => ["approved", "sent", "sent_or_booked", "done", "completed"].includes(st);
const grow = (el: HTMLTextAreaElement | null) => { if (el) { el.style.height = "auto"; el.style.height = `${Math.min(el.scrollHeight, 200)}px`; } };
/* 12/24 QA: 어제 글인데 "08:40"만 나왔다. 오늘이 아니면 날짜를 붙인다 */
const kstDay = (ms: number) => new Date(ms + 9 * 3600_000).toISOString().slice(0, 10);
const when = (iso?: string) => {
  const t = iso ? Date.parse(iso) : NaN;
  if (Number.isNaN(t)) return "";
  const day = kstDay(t);
  if (day === kstDay(Date.now())) return hm(iso);
  return `${day === kstDay(Date.now() - 86400_000) ? "어제" : `${Number(day.slice(5, 7))}월 ${Number(day.slice(8))}일`} ${hm(iso)}`;
};

const slotText = (start: string, end: string) => {
  const k = new Date(Date.parse(start) + 9 * 3600_000);
  return `${k.getUTCMonth() + 1}월 ${k.getUTCDate()}일 (${"일월화수목금토"[k.getUTCDay()]}) ${hm(start)}~${hm(end)}`;
};

const by = (c: Cancellation) => (c.cancelled_by === "parent" ? "보호자가" : "선생님이");

/** 이어 간 부탁으로 가는 길. 새 요청 번호는 서버가 이 글의 처리 과정에 남긴다. 받은함에 글이 생기기 전이면 상담 화면으로, 갈 곳이 없으면 만든 것만 알린다 */
function Continued({ id, state }: { id: string; state?: unknown }) {
  const made = useRequest(id).data?.request;
  const card = useCardsOf([id]).data?.get(id);
  if (!made) return null;
  const name = MIXED[made.type] ?? "새", to = card ? `/teacher/inbox/${card.id}` : made.type === "consultation" ? `/teacher/consults/${id}` : "";
  return (
    <OnCard ok title={`${name} 요청을 만들었어요`}>
      <Facts rows={[...(made.child_name ? [["아이", made.child_name] as [string, string]] : []), ["내용", made.title]]} />
      {to && <div className="bt"><Link to={to} state={state} className="btn pri">{name} 글 보기</Link></div>}
    </OnCard>
  );
}

/* 12/24 QA: 상담 카드만 봐도 앞뒤 사정을 알게 한다. 이어서 보낸 앞 신청 글과 그때 취소한 이유,
   시간 바꾸기의 원래 시간·이유, '맞는 시간이 없어요'로 적은 글. 없으면 그리지 않는다 */
function ConsultSoFar({ d }: { d: Detail }) {
  const prev = d.previous_request;
  const ended = prev?.cancellations.at(-1);
  const moved = d.cancellations?.filter((c) => c.rescheduled).at(-1);
  const wish = d.parent_wish;
  if (!prev && !moved && !wish) return null;
  return (
    <section className="card" style={{ gap: 10, padding: "12px 14px" }} aria-label="지금까지 상담 이야기">
      {prev && (
        <div>
          <p className="hl">앞서 신청한 {KIND[prev.type] ?? "요청"} · {slotText(prev.created_at, prev.created_at).replace(/ \d\d:\d\d~\d\d:\d\d$/, "")}</p>
          <p className="fn" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>“{prev.body}”</p>
          {ended && <p className="fn" style={{ overflowWrap: "anywhere" }}>{by(ended)} 취소했어요 · 원래 {slotText(ended.period.start, ended.period.end)} · 이유: {ended.reason}</p>}
        </div>
      )}
      {moved && (
        <div>
          <p className="hl">{by(moved)} 시간을 바꾸기로 했어요</p>
          <p className="fn" style={{ overflowWrap: "anywhere" }}>원래 {slotText(moved.period.start, moved.period.end)} · 이유: {moved.reason}</p>
        </div>
      )}
      {wish && (
        <div>
          <p className="hl">보호자가 맞는 시간이 없다고 했어요 · {when(wish.at)}</p>
          <p className="fn" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>“{wish.text}”</p>
        </div>
      )}
    </section>
  );
}

function RuleProposal({ d, back }: { d: Detail; back: { to: string; label: string } }) {
  const decide = useRuleDecision();
  const qc = useQueryClient();
  const nav = useNavigate();
  const [error, setError] = useState("");
  const rule = d.rule;
  const act = async (decision: "activate" | "decline") => {
    if (!rule || decide.isPending) return;
    setError("");
    try {
      await decide.mutateAsync({ ruleId: rule.id, decision });
      await qc.invalidateQueries({ queryKey: ["v2-inbox"] });
      nav(back.to);
    } catch (e) {
      setError(e instanceof ApiError && e.status === 409 ? "이미 처리한 제안이에요. 받은함에서 새로 확인해 주세요." : "처리하지 못했어요. 다시 눌러 주세요.");
    }
  };
  return (
    <>
      <header className="hd sm"><div className="f1"><Link to={back.to} className="back"><Back />{back.label}</Link><h1>AI 답변 규칙 제안</h1></div></header>
      <main className="main">
        {rule ? (
          <section className="card" style={{ gap: 14 }}>
            <div><p className="hl">앞으로 이 규칙을 사용할까요?</p><p className="fn">선생님이 ‘{REASON_LABEL[rule.reason_code] ?? rule.reason_code}’로 답변 초안을 여러 번 거절했어요. 같은 문제가 반복되지 않도록 AI가 제안했어요.</p></div>
            <div><p className="cap">AI가 다음 초안에 참고할 내용</p><p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{rule.rule_text}</p></div>
            <p className="fn">켜면 앞으로 비슷한 답변 초안을 만들 때 참고해요. 학부모에게 답변을 자동으로 보내지는 않아요.</p>
            {error && <p className="fn" role="alert">{error}</p>}
            <div className="row" style={{ gap: 8 }}>
              <button type="button" className="btn gray f1" disabled={decide.isPending} onClick={() => void act("decline")}>제안 거절</button>
              <button type="button" className="btn pri f1" disabled={decide.isPending} onClick={() => void act("activate")}>{decide.isPending ? "처리하는 중" : "규칙 켜기"}</button>
            </div>
          </section>
        ) : <section className="card"><p className="fn">규칙 내용을 불러오지 못했어요. 받은함에서 다시 열어 주세요.</p></section>}
      </main>
    </>
  );
}

export default function ThreadV2() {
  const { cardId = "" } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["v2-card", cardId], queryFn: () => api<Detail>(`/api/v1/cards/${cardId}`), refetchInterval: 15_000 }); /* 열어 둔 사이 보호자가 덧붙인 말도 보인다. 쓰던 답장(edit)은 그대로다 */
  /* 고쳐 쓰던 답장은 이 글에만 남긴다. 받은함·사진 화면에 다녀오거나 새로 열어도 그대로고(12/30 QA), 보내거나 '처음 초안으로'를 누르거나 로그아웃하면 지운다 */
  const { user } = useSession();
  const editKey = `reply.${user?.id}.${cardId}`;
  const evKey = `reply.ev.${user?.id}.${cardId}`;
  const [edit, setEditText] = useState(() => readDraft(editKey));
  const setEdit = (text: string | null) => { setEditText(text); keepDraft(editKey, text ?? ""); };
  const [sent, setSent] = useState(false);
  const toast = useToast();
  const [sendError, setSendError] = useState("");
  const [busy, setBusy] = useState(false);
  const [slot, setSlot] = useState<number>();
  const [typing, setTyping] = useState(false);
  const [evDraft, setEvDraftState] = useState<EvidenceDraft>(() => readEvidenceDraft(evKey));
  const setEvidenceDraft = (next: EvidenceDraft) => { setEvDraftState(next); keepEvidenceDraft(evKey, next); };
  const prevEditKey = useRef(editKey);
  useEffect(() => {
    if (prevEditKey.current === editKey) return;
    prevEditKey.current = editKey;
    setEditText(readDraft(editKey));
    setEvDraftState(readEvidenceDraft(evKey));
  }, [editKey, evKey]);
  /* 12/23 상태별 행동: 이유 시트 */
  const [sheet, setSheet] = useState<SheetKind | null>(null);
  /* 답장하면서 앨범에 사진 보내기: 고르는 시트와, 이 글에서 앨범으로 보낸 장수 */
  const [photos, setPhotos] = useState(false);
  const [album, setAlbum] = useState({ card: "", n: 0 });
  /* 아래 입력창 높이만큼 대화 아래 여백을 둔다(입력창이 글 길이로 늘어남) */
  const barRef = useRef<HTMLDivElement>(null);
  const [barH, setBarH] = useState(120);
  useEffect(() => {
    const el = barRef.current; if (!el) return;
    const ro = new ResizeObserver(() => setBarH(el.offsetHeight)); ro.observe(el); return () => ro.disconnect();
  });
  /* 채팅에서 열었으면 채팅으로 돌아간다. 답을 보낸 뒤에도 같다 */
  const from = (useLocation().state as { back?: { to: string; label: string } } | null)?.back;
  const back = from ?? { to: "/teacher/inbox", label: "받은함" };
  const d = q.data;
  const choosing = !!d?.parent_choices?.length;
  const reviews = useReviewList(choosing || (d?.card.kind === "reply_draft" && d.timeline.some((t) => t.action === "held")) ? undefined : false); /* AI가 멈춘 적이 있는 답장은 그 까닭과 다시 점검 길을 보인다 */
  const { list: reviewList, decide } = useStaffReviews();
  const mine = useMyConsultation(choosing ? cardId : undefined, d?.card.version);
  /* 확인이 여러 건이면 선생님이 지금 할 수 있는 것부터 보인다. AI가 다시 점검 중인 건에는 단추가 없다 */
  const pending = reviews.data?.filter((r) => r.target.card_id === cardId);
  const review = pending?.find((r) => r.allowed_actions.length) ?? pending?.[0];
  const mixed = useFollowups().byCard.get(cardId) ?? []; /* 이 글에 섞인 다른 부탁(12/28 성주: 한 글에서 끝낸다) */
  /* 원장 보고 카드만 남은 글 가운데 AI가 정해진 안내를 이미 보낸 것(서버 answered_by=agent) */
  const answered = useAiAnswered(d?.card.kind === "director_report").data;
  /* 12/22: 메신저처럼 처음 열면 맨 아래(최근 글과 AI 요청)가 보이게 */
  const mainRef = useRef<HTMLElement>(null);
  const lock = useRef(false); /* 버튼이 잠긴 모양으로 바뀌기 전에 한 번 더 눌려도 한 번만 보낸다 */
  const latest = useLatest(mainRef, !!d, cardId, d?.messages.length ?? 0);
  if (!d) return (
    <>
      <header className="hd sm"><div className="f1"><Link to={back.to} className="back"><Back />{back.label}</Link><h1> </h1></div></header>
      {q.isError && <main className="main"><LoadFail title="글을 불러오지 못했어요" onRetry={() => void q.refetch()} /></main>}
    </>
  );
  /* 보호자 글이 없는 카드(반 알림장 확인·규칙 제안)는 답장할 글이 아니다. 처리하는 화면으로 보낸다 */
  if (d.card.kind === "daily_note") return <Navigate to="/teacher/notes/check" replace />;
  if (d.card.kind === "rule_proposal") return <RuleProposal d={d} back={back} />;
  const child = d.request?.child_name ?? "";
  /* 서버는 저장한 번호순으로 준다. 보낸 시각과 어긋나면 답장이 보호자 글 위에 떠서 시각순으로 놓는다 */
  const msgs = [...d.messages].sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at) || a.id - b.id);
  const originalDraft = d.card.draft.text ?? "";
  const draft = edit ?? originalDraft;
  const changed = edit !== null && edit !== originalDraft;
  const attachable = d.evidence.filter((e): e is Evidence & { chunk_id: number } => typeof e.chunk_id === "number" && e.parent_visible === true && e.source_kind !== "director_instruction");
  const excluded = evDraft.excluded;
  const dropAll = evDraft.dropAll === true;
  const excludedSet = new Set(excluded);
  const isExcluded = (id: number) => dropAll || excludedSet.has(id);
  const keptAttachable = attachable.filter((e) => !isExcluded(e.chunk_id));
  const dropEvidence = (dropAll && attachable.length > 0) || (excluded.length > 0 && keptAttachable.length < attachable.length);
  const toggleEvidence = (id: number) => {
    if (dropAll) {
      setEvidenceDraft({ excluded: attachable.filter((e) => e.chunk_id !== id).map((e) => e.chunk_id), dropAll: false });
      return;
    }
    const next = excluded.includes(id) ? excluded.filter((x) => x !== id) : [...excluded, id];
    setEvidenceDraft({ excluded: next, dropAll: false });
  };
  const choices = d.parent_choices ?? [];
  const picked = slot ?? choices[0]?.slot_id;
  /* 받은함·홈의 목록과 숫자는 30초 동안 옛것을 쓰므로, 처리한 뒤에는 모두 새로 읽는다 */
  const refresh = () => { void qc.invalidateQueries(); };
  /* 잘 됐다는 안내는 화면이 바뀌어도 위에 남는다(12/25). 기다리지 않고 바로 돌아간다 */
  const done = (title: string, sub?: string, to = back.to) => { dropDraft(editKey); dropEvidenceDraft(evKey); setSent(true); toast({ kind: "ok", title, sub }); refresh(); allowDraftLeave(); nav(to, to !== back.to && from ? { state: { back: from } } : undefined); };
  /* 409면 최신 글을 새로 불러온다(쓰던 답장은 그대로 둔다). 새로 고치라는 말만 하면 옛 판으로 계속 막힌다 */
  const failed = (error: unknown, fallback: string) => {
    if (error instanceof ApiError && error.status === 409) {
      refresh();
      setSendError(directorSpoke(error) ?? (error.code === "CARD_VERSION_CONFLICT" ? "그 사이 글이 바뀌어서 새로 불러왔어요. 내용을 보고 다시 눌러 주세요." : `${error.message} 최신 내용을 새로 불러왔어요.`));
    } else setSendError(error instanceof ApiError && error.status < 500 && error.message ? error.message : fallback); /* 서버가 멈췄거나 인터넷이 끊기면 무엇이 안 됐는지로 알린다 */
  };
  const send = async () => {
    if (lock.current) return;
    lock.current = true; setBusy(true); setSendError("");
    try {
      const edited = changed || dropEvidence;
      const editedContent = {
        text: draft,
        ...(dropEvidence ? { evidence_chunk_ids: keptAttachable.map((e) => e.chunk_id) } : {}),
      };
      await api(`/api/v1/cards/${cardId}/decisions`, { method: "POST", body: JSON.stringify({ version: d.card.version, decision: edited ? "edit_approve" : "approve", ...(edited ? { edited_content: editedContent } : {}) }) });
      done("보호자에게 보냈어요", mixed.length ? "이 글에 이어 갈 일이 남아 있어요" : undefined);
    } catch (error) {
      failed(error, "보내지 못했어요. 쓴 글은 그대로 있어요. 다시 눌러 주세요.");
    } finally { lock.current = false; setBusy(false); }
  };
  const book = async () => {
    if (lock.current || picked === undefined) return;
    lock.current = true; setBusy(true); setSendError("");
    try {
      await api(`/api/v1/cards/${cardId}/bookings`, { method: "POST", body: JSON.stringify({ version: d.card.version, slot_id: picked }) });
      /* 12/22 확정하면 그 상담 화면으로 이어진다(들어가기·늦어짐·녹음은 거기서) */
      const rid = d.request?.id;
      done("상담 시간을 확정했어요", undefined, rid ? `/teacher/consults/${rid}` : undefined);
    } catch (error) {
      failed(error, "상담 시간을 확정하지 못했어요. 다시 눌러 주세요.");
    } finally { lock.current = false; setBusy(false); }
  };
  const DONE: Partial<Record<SheetKind, (b: ActionBody) => [string, string?]>> = {
    escalate: () => ["원장님께 보고했어요"],
    hold: (b) => ["보류했어요", b.until ? `${dayText(b.until)}에 다시 볼게요` : undefined],
    dismiss: () => ["거절했어요", "고른 이유가 보호자에게 갔어요"],
    consult_dismiss: () => ["상담을 거절했어요", "고른 이유가 보호자에게 갔어요"],
    reject_time: () => ["고른 시간을 거절했어요", `${AGENT.schedule}가 다른 시간을 고르고 있어요`],
    complete: () => ["처리 완료했어요"],
  };
  /* 시트에서 고른 행동. 실패는 시트가 보여 주므로 여기서 잡지 않는다 */
  const submit = async (b: ActionBody) => {
    await submitAction(cardId, d.card.version, b);
    setSheet(null);
    refresh();
    const msg = DONE[b.kind]?.(b);
    if (msg) done(...msg);
  };
  /* 시트 없이 바로 하는 행동(일반으로·재개·원장님께 보고·이유 없이 처리 완료) */
  const quick = async (path: "reclassify" | "decisions", body: object, ok?: string) => {
    if (lock.current) return;
    lock.current = true; setBusy(true); setSendError("");
    try {
      await api(`/api/v1/cards/${cardId}/${path}`, { method: "POST", body: JSON.stringify({ version: d.card.version, ...body }) });
      refresh();
      if (ok) done(ok);
    } catch (error) {
      failed(error, "처리하지 못했어요. 다시 눌러 주세요.");
    } finally { lock.current = false; setBusy(false); }
  };
  /* AI가 부탁한 확인도 이 글에서 끝낸다(12/28 성주: 한 가지 일은 한 화면에서만) */
  const check = (r: StaffReview, action: ReviewAction, ok = ACTION[action].done) => {
    setSendError("");
    decide.mutate({ id: r.id, version: r.version, action, consultCard: cardId }, {
      onSuccess: async () => {
        /* 확인으로 풀리지 않은 일은 목록에 남는다. 다시 읽은 목록을 보고 말한다 */
        const again = ok === ACTION.confirm.done ? await reviewList.refetch() : undefined;
        toast({ kind: "ok", title: again?.isSuccess && again.data.some((x) => x.id === r.id) ? STAYS : ok });
        refresh();
      },
      onError: (error) => failed(error, "처리하지 못했어요. 다시 눌러 주세요."),
    });
  };
  /* 온 줄: AI가 한 일 한 줄(맨 위 확인할 것 라벨은 붙이지 않는다, 12/21) */
  /* 12/22 성주: 온 줄 = 무엇을 했나(근거) + 무엇을 확인할까(있으면) + 선생님이 할 일. 이유는 구체적인 것부터(초안 위험 이유 → 검사 문제 → 검토 이유) */
  /* 초안이 비었거나 확인이 필요한 까닭은 서버가 준 것을 모두 보인다. 까닭이 없으면 지어내지 않는다 */
  const flags = d.card.draft;
  const reasons = draftReasons(d);
  const warnText = reasons.length ? reasons.join("\n") : review ? reasonText(review) : "";
  /* #569 태웅님 점검: 보호자가 아직 시간을 안 고른 상담은 보낼 답장이 없다(보내면 409). 되묻는 글(reply_draft)만 답장 칸을 연다 */
  const waitingParent = !choices.length && d.request?.type === "consultation" && d.card.kind !== "reply_draft" && !sentDone0(d.card.status);
  /* 이미 처리한 글은 다시 보낼 수 없다(보내면 409). 답장 칸 대신 어떻게 끝났는지를 보여 준다 */
  const closed = sentDone0(d.card.status) || d.card.status === "rejected";
  /* 원장 보고 카드는 원장님만 처리한다(선생님이 답을 보내면 서버가 막는다). 답장 칸 대신 지금 어떤 글인지 보여 준다 */
  const reported = !closed && d.card.kind === "director_report";
  const told = reported && !!answered?.some((r) => r.id === d.request?.id);
  /* 원장님께 올린 글은 지시가 와야 답장도 상담 확정도 된다(그 전엔 서버가 막는다) */
  const held = !closed && !reported && d.request?.status === "escalated";
  /* 원장님이 담당을 다른 선생님께 넘긴 글은 그 선생님만 처리한다(서버 규칙, my_turn). 반 글이라 보이기만 한다 */
  /* #773: 원비·환불처럼 원장님이 직접 답하는 글은 서버가 담당의 역할(assignee.role)로 알려 준다 */
  const directorOwns = !closed && !reported && !held && d.card.assignee?.role === "director";
  const handed = directorOwns || (!closed && !reported && !held && d.card.my_turn === false) ? d.card.assignee?.display_name ?? "다른 선생님" : "";
  /* AI가 확인을 부탁한 상담은 확인을 먼저 남겨야 시간을 확정할 수 있다(서버 규칙). 확인 단추도 이 글에 있다 */
  const open = !closed && !reported && !held && !handed && choosing;
  /* 상담 시간은 지금 담당 선생님만, 보류가 풀린 뒤에만 확정할 수 있다(서버 규칙) */
  const notMine = open && mine.data === null;
  const paused = open && !notMine && d.card.status === "on_hold";
  const toCheck = open && !notMine && !paused ? review : undefined;
  const directed = closed || held ? "" : d.director_instruction?.text ?? "";
  /* 검사를 통과하지 못한 초안과 근거가 모자라 멈춘 초안은 고친 글만 나간다(서버 규칙). 막힐 보내기 대신 고쳐 쓰기를 먼저 낸다 */
  const limit = editOnly(d);
  const mustEdit = !!limit && draft.trim() === originalDraft.trim();
  const consultType = d.request?.type === "consultation";
  const dropped = d.card.status === "rejected" || (consultType && d.request?.status === "rejected");
  const reply = d.card.kind === "reply_draft";
  const booked = consultType && ["sent_or_booked", "completed"].includes(d.request?.status ?? "");
  /* 12/23 상태: 긴급인지 정하기(risk uncertain) · 보류 · 보낸 뒤 마무리(민원이거나 보호자가 읽음) · 긴급 */
  const risk = d.request?.risk_level ?? "";
  /* 서버는 문의·민원만 다시 분류한다(RECLASSIFY_TYPES). 그 밖의 글에 일반/긴급 버튼을 내면 늘 409 */
  const judge = risk === "uncertain" && ["inquiry", "complaint"].includes(d.request?.type ?? "") && !closed && !reported && !held && !handed; /* 원장님이 맡은 글은 원장님이 정한다 */
  /* 다시 보기(resume)는 글과 요청이 함께 보류일 때만 된다(서버 규칙). 검토가 걸어 둔 보류는 풀리기를 기다린다 */
  const onHold = !closed && !reported && !handed && d.card.status === "on_hold" && d.request?.status === "on_hold";
  /* 그 밖에 보류됐거나 담당이 아직 없는 답장도 보낼 수 없다(서버 규칙: 카드가 확인 필요일 때만) */
  const stopped = !closed && !reported && !held && !handed && !judge && !onHold && d.card.kind === "reply_draft" && ["on_hold", "unassigned"].includes(d.card.status) ? d.card.status : undefined;
  /* 도구 장애처럼 다시 점검해야 풀리는 글은 고쳐 써도 서버가 보내기를 막는다(409). 입력창 대신 다시 점검으로 안내한다 */
  const stuck = !closed && !reported && !held && !handed && !judge && !onHold && !stopped && !!review && replyCard(review) && !inboxReply(review);
  /* 보류·거절·원장님께 보고·시간 거절은 확인 필요인 글에만 된다(서버 규칙) */
  const decidable = ["pending", "in_review"].includes(d.card.status) && ["awaiting_review", "needs_info"].includes(d.request?.status ?? "");
  /* 상담을 잡은 뒤 보호자가 이어 쓴 글이다. 답하거나 답장 없이 마무리하고, 상담 시간은 그대로 둔다(서버 규칙) */
  const wrote = reply && !!d.card.after_booking;
  const holdUntil = d.request?.hold_until ?? null;
  const readAt = d.request?.parent_confirmed_at ?? null;
  /* 처리 완료(complete)는 보낸 민원 답장과, AI가 일부만 답해 나머지를 알려 드리기로 하고 그대로 보낸 문의 답장(partial)에만 된다(서버 규칙 wrap_up_left) */
  const promised = d.request?.type === "inquiry" && !!d.card.draft.partial;
  /* 보호자가 이어 써서 물러난 글은 마무리가 안 된다(서버 규칙). 단추 대신 새 카드로 보낸다 */
  const moved = !!d.card.passed_over && d.card.status === "done" && (d.request?.type === "complaint" || promised) && d.request?.status !== "completed";
  const wrap = !moved && !consultType && !handed && d.card.assignee?.role !== "director" && (d.request?.type === "complaint" || promised) && d.request?.status === "sent_or_booked" && reply && d.card.status === "done";
  const urgent = risk === "urgent";
  const escalated = d.request?.status === "escalated";
  const afterRead = !!readAt && msgs.some((m) => m.sender_role === "parent" && m.created_at > readAt);
  /* 원장님 지시는 선생님만 보는 근거라 AI가 보고 쓴 자료 수에서 뺀다. 종류를 모르는 옛 응답이면 세지 않는다 */
  const n = d.evidence.filter((e) => e.source_kind === "document").length;
  const counted = d.evidence.every((e) => e.source_kind);
  /* 12/22 성주: 맨 앞에 선생님께 지금 바라는 것 한 문장(굵게) → 왜(확인할 이유) → 어디서 하나 → 맨 아래 작게 AI가 한 일과 근거 */
  const flagged = reasons.length > 0;
  /* 선생님이 할 일이 없는 상태는 맨 아래 한 줄에서만 말한다(12/28 성주: 말풍선에 다 넣어서 헷갈린다) */
  const canRecheck = !!review?.allowed_actions.includes("recheck");
  const idle = moved || wrap ? ""
    : closed ? (dropped ? (consultType ? "진행하지 않는 상담이에요" : "진행하지 않기로 한 글이에요") : mixed.length ? "" : "처리가 끝난 글이에요")
    : told ? "선생님이 답할 일은 없어요. 원장님께도 알려 두었어요."
    : reported ? "원장님이 확인하는 글이에요. 확인한 뒤 이어서 처리돼요."
    : held ? "원장님 지시를 기다리고 있어요. 지시가 오면 여기에서 이어서 할 수 있어요."
    : directorOwns ? "원장님이 직접 답하는 글이에요"
    : handed ? `원장님이 담당을 바꿨어요. ${handed.replace(/ ?선생님$/, "")} 선생님이 답하는 글이에요.`
    : judge || onHold ? ""
    : stuck ? (canRecheck ? "" : "확인을 기다리고 있어요. 끝나면 답장을 보낼 수 있어요.")
    : stopped ? (stopped === "on_hold" ? "보류해 둔 글이에요. 보류가 풀리면 답장을 보낼 수 있어요." : "원장님이 담당을 정하면 그 선생님이 답장을 보낼 수 있어요")
    : waitingParent ? "보호자가 시간을 고르면 여기에서 확정할 수 있어요"
    : notMine ? "지금 담당인 선생님만 시간을 확정할 수 있어요. 담당은 원장님이 바꿀 수 있어요."
    : paused ? "보류해 둔 상담이에요. 보류가 끝나면 시간을 확정할 수 있어요."
    : toCheck && !toCheck.allowed_actions.length ? "다른 담당자의 확인을 기다리고 있어요. 끝나면 시간을 확정할 수 있어요."
    : "";
  const ask0 = idle || closed ? ""
    : toCheck ? "시간을 확정하기 전에 확인할 것이 있어요"
    : choices.length ? "상담 시간을 하나 골라 확정해 주세요"
    : stuck ? "다시 점검해야 답장을 보낼 수 있어요"
    : !originalDraft ? "답장을 직접 써 주세요"
    : limit ? "고쳐 쓴 답장만 보낼 수 있어요"
    : flagged ? "답장을 보내기 전에 확인할 것이 있어요"
    : review ? reasonText(review).replace(/[.。]\s*$/, "")
    : CHECK_DRAFT;
  const ask = moved ? "보호자가 이어 써서 새 카드에서 이어 답해요" : judge ? "일반인지 긴급인지 정해 주세요" : onHold ? "보류한 글이에요" : wrap ? (readAt ? `보호자가 ${when(readAt)}에 답을 읽었어요` : "보호자가 아직 답을 읽지 않았어요") : ask0;
  const why0 = toCheck ? reasonText(toCheck) : closed || reported || held || handed || waitingParent || choices.length ? ""
    : !originalDraft ? warnText || (flags.no_evidence && d.card.check_result ? "원 자료에서 답을 찾지 못해 초안을 쓰지 않았어요." : "")
    : flagged ? warnText : limit ? `${limit === "unchecked" ? "검사를 통과하지 못한" : "근거가 모자란"} 초안이에요.` : "";
  /* 긴급인지 못 정한 까닭은 서버가 준 것(위험 이유·검사 지적·경고)을 모두 보인다 */
  const why = judge ? warnText
    : onHold ? (holdUntil ? `${dayText(holdUntil)}에 선생님 차례로 다시 올라와요.` : "다시 볼 날이 되면 선생님 차례로 다시 올라와요.")
    : wrap && promised ? "보호자에게 나머지는 확인한 뒤 알려 드리기로 했어요. 알려 드린 뒤 마무리해 주세요."
    : wrap ? (!readAt ? "" : afterRead ? "그 뒤로 보호자가 글을 남겼어요. 읽어 보고 마무리해 주세요." : "그 뒤로 새 글은 없어요. 더 할 일이 없으면 마무리해 주세요.")
    : why0;
  /* ⋯ 메뉴: 끝난 글·마무리·긴급인지 정하기·보류 중·원장님이 맡은 글에는 없다 */
  const menu = wrote && !handed && !stopped ? [{ label: "답장 없이 마무리", sub: "상담 시간은 그대로예요", onClick: () => void quick("decisions", { decision: "complete" }, "마무리했어요") }]
    : closed || wrap || judge || onHold || reported || held || handed || !decidable ? [] : choices.length || (consultType && !reply)
    ? [
      ...(choices.length ? [{ label: "시간 거절", sub: "다른 시간을 다시 받아요", onClick: () => setSheet("reject_time" as const) }] : []),
      { label: "상담 거절", sub: "이유가 보호자에게 가요", danger: true, onClick: () => setSheet("consult_dismiss" as const) },
    ]
    : [
      { label: "보류", sub: "다시 볼 날을 정해요", onClick: () => setSheet("hold" as const) },
      { label: escalated || urgent ? "원장님께 보고됨" : "원장님께 보고", disabled: escalated || urgent, onClick: () => setSheet("escalate") },
      { label: "거절", sub: "이유가 보호자에게 가요", danger: true, onClick: () => setSheet(consultType ? "consult_dismiss" as const : "dismiss" as const) },
    ];
  /* 보내면 서버가 초안 칸을 보낸 글로 바꾼다. 그래서 끝난 글에서 자료가 없으면 선생님이 직접 쓴 글인지 알 수 없어 초안이라고 하지 않는다 */
  const did = judge || wrap || held || !counted || (!n && (closed || idle || onHold || stuck)) ? "" : originalDraft ? (n ? `원 자료 ${n}개를 보고 쓴 초안이에요` : "참고한 원 자료 없이 쓴 초안이에요") : "";
  /* 받은 때는 접수 시각이다. 글 목록의 첫 글로 보면 답장이 먼저 올 때 보낸 시각이 받은 시각으로 나온다 */
  const first = d.request?.created_at ?? msgs.find((m) => m.sender_role === "parent")?.created_at ?? msgs[0]?.created_at;
  /* 12/22 학부모 상세처럼 맨 위 4단계 + 시각. 시각은 처리 기록(timeline)에서 */
  const consult = choices.length > 0 || d.request?.type === "consultation";
  const STEPS = told ? ["접수", "AI 안내", "보냄"] : consult ? ["접수", "시간 후보", "보호자 선택", dropped ? "취소됨" : "확정"] : ["접수", "AI 초안", "선생님 확인", "보냄"];
  const sentDone = ["approved", "sent", "sent_or_booked", "done", "completed"].includes(d.card.status);
  const memo = !sentDone && d.card.draft.teacher_note?.trim() ? d.card.draft.teacher_note.trim() : "";
  const nowStep = (wrote && booked) || (sentDone && (!consult || booked || dropped)) ? 4 : consult ? (choices.length ? 3 : 1) : 2;
  const last = (is: (t: Step) => boolean) => d.timeline.filter(is).at(-1)?.created_at;
  const at = (k: string) => last((t) => t.action === k);
  const step = told ? STEPS.length : nowStep;
  const toldAt = told ? msgs.filter((m) => m.sender_type === "agent").at(-1)?.created_at : undefined;
  const stepAt = told ? [first, toldAt, toldAt] : consult ? [first, at("info_requested"), last(chose), dropped ? last((t) => ["cancelled", "dismissed", "rejected"].includes(t.action)) : at("booked")]
    : [first, at("drafted"), at("approved"), at("sent")];
  /* 단순 답장은 안내 카드와 입력창이 같은 일을 두 번 설명하지 않게 입력창에 모은다. 판단·근거·경고가 있으면 AI 안내를 유지한다. */
  const followed = [...new Set(d.timeline.flatMap((t) => { const id = (t.detail as { followup_request_id?: unknown } | null)?.followup_request_id; return typeof id === "string" && id !== d.request?.id ? [id] : []; }))];
  const compactDraft = reply && ask === CHECK_DRAFT && !why && !memo && !directed && !d.evidence.length && !mixed.length;
  const showSlots = choices.length > 0 && !held && !closed;
  const recheckHere = !!review && !closed && !reported && !held && !handed && replyCard(review) && canRecheck && !stuck;
  /* 온은 할 일이나 새로 알릴 것이 있을 때만 말한다. 이미 보이는 결과(보낸 답장, 확정한 상담)는 다시 말하지 않는다 */
  const slotsCard = showSlots || recheckHere;
  /* 온은 한 번만 말한다: 두 가지 일이 왔는지, 까닭, 지금 할 일 순서. 까닭은 서버 글 그대로 둔다 */
  const dot = (x: string) => (x && !/[.。?!]$/.test(x) ? `${x}.` : x);
  const left = reply && sentDone ? mixedNames(mixed).map((n) => (n === "상담" ? "상담 부탁이 남아 있어요." : "문의가 남아 있어요.")).join(" ") : "";
  const together = !mixed.length || left ? left : `${togetherLine(d.request?.type, mixed[0].target.work_type)}.`;
  const say = [together, ...(wrap || onHold || ask.endsWith("확인할 것이 있어요") ? [dot(ask), why] : [why.includes("\n") ? `${why}\n` : dot(why), dot(ask)])].filter(Boolean).join(" ").replace("\n ", "\n");
  const speaks = !compactDraft && !!(directed || say || memo || slotsCard || followed.length);
  const sources = !compactDraft && (did || (reply && d.evidence.length > 0));
  /* 카드가 둘이면 자료는 한 줄로 접어 상담 카드가 입력창에 가려지지 않게 한다 */
  const sourceLine = !sources ? null : mixed.length > 0 && d.evidence.length > 0
    ? <details className="fn srcs"><summary style={{ cursor: "pointer", minHeight: 32, display: "inline-flex", alignItems: "center", gap: 2, listStyle: "none" }}>{did || (n ? `근거 자료 ${n}개` : "근거 자료")}<span className="chev" style={{ display: "inline-flex" }}><Chev /></span></summary><EvidenceChips items={d.evidence} /></details>
    : <div className="fn srcs" style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: 6 }}>{did}{d.evidence.length > 0 && <EvidenceChips items={d.evidence} />}</div>;
  return (
    <>
      <header className="hd sm">
        <div className="f1">
          <Link to={back.to} className="back" style={from && { display: "inline-flex" }}><Back />{back.label}</Link>
          <h1>{child && <>{child}<span className="dot">·</span></>}{allNames(KIND[d.request?.type ?? ""] ?? "문의", mixed).map((n, i) => <Fragment key={n}>{i > 0 && <span className="dot">·</span>}{n}</Fragment>)}</h1>
          {first && <p className="sub num">{when(first)}에 받은 글</p>}
          {/* 알림장에 온 답장이면 어느 날 알림장인지 알려 주고 그 아이 알림장으로 간다(FB-033-3). 글이 길어도 보이게 제목 아래에 둔다 */}
          {d.request?.source_note && (
            <Link to={`/teacher/notes/${d.request.source_note.note_id}?date=${d.request.source_note.note_date}`} state={{ back: { to: `/teacher/inbox/${cardId}`, label: "받은 글" } }}
              className="row num" style={{ gap: 4, minHeight: 40, width: "fit-content", color: "var(--blue)", fontSize: 14, fontWeight: 700 }}>{mdText(d.request.source_note.note_date)} 알림장에 온 답장<span className="chev"><Chev /></span></Link>
          )}
        </div>
        <MoreMenu items={menu} />
      </header>
      {sheet && <ReasonSheet kind={sheet} onClose={() => setSheet(null)} onSubmit={submit} />}
      <main ref={mainRef} className="main bb" style={{ gap: 10, paddingBottom: barH + 16 }}>
        {d.escalation_note && <section aria-label="원장님께 물은 말" className="card tight">
          <p className="cap">원장님께 물은 말</p><p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{d.escalation_note.text}</p>
          <p className="fn num">{d.escalation_note.by.display_name} · {when(d.escalation_note.at)}</p>
        </section>}
        {/* 원장님 카드(CardDetail)와 같은 까닭 한 줄. 서버가 준 것이 없으면 적지 않는다 */}
        {urgent && <p className="uband">긴급{escalated ? " · 원장님께 보고됨" : ""}{d.card.draft.risk_reason?.trim() && <span className="uwhy">{d.card.draft.risk_reason.trim()}</span>}</p>}
        <ol className="stepbar" aria-label="진행 단계" style={{ gridTemplateColumns: `repeat(${STEPS.length},1fr)` }}>
          {STEPS.map((n, i) => (
            <li key={n} className={i < step ? "d" : i === step ? "n" : ""}>
              <i />{n}{i < step && stepAt[i] && <time>{when(stepAt[i])}</time>}
            </li>
          ))}
        </ol>
        {msgs.map((m, k) => {
          const parent = m.sender_role === "parent";
          const agent = m.sender_type === "agent";
          const side = (x?: typeof m) => (x ? (x.sender_role === "parent" ? "p" : x.sender_type === "agent" ? "a" : "t") : "");
          const last = side(msgs[k + 1]) !== side(m) || msgs[k + 1]?.sender_label !== m.sender_label;
          const firstOf = side(msgs[k - 1]) !== side(m) || msgs[k - 1]?.sender_label !== m.sender_label;
          return (
            <Fragment key={m.id}>
              {firstOf && <Who side={side(m) as "p" | "t" | "a"} child={child} sender={m.sender_label} role={m.sender_role} />}
              <div className={`bub ${parent ? "in" : agent ? "auto" : "me"}`} style={{ whiteSpace: "pre-wrap", ...(last ? {} : { marginBottom: -6 }) }}>{m.body}</div>
              {last && <p className="meta num" style={{ marginTop: -4, alignSelf: parent ? "flex-start" : "flex-end" }}>{when(m.created_at)}</p>}
            </Fragment>
          );
        })}
        <ConsultSoFar d={d} />
        {closed && sourceLine}
        {speaks && <OnSay say={say}>
          {directed && <p className="say" style={{ whiteSpace: "pre-wrap" }}><b>원장님 지시</b><br />{directed}</p>}
          {/* 검사를 거치지 않은 글이라 '확인 전'을 붙이고, 선생님만 본다(답장 칸에 넣지 않음) */}
          {memo && (
            <div className="memo">
              <p className="mb">{memo}</p>
              <p className="mf">AI 메모 · 확인 전이에요. 보호자에게는 보이지 않아요.</p>
            </div>
          )}
          {showSlots && (
            <OnCard title={`보호자가 고른 시간 ${choices.length}개`} agent={AGENT.schedule}>
              <div className="slots" role="radiogroup" aria-label="보호자가 고른 시간">
                {choices.map((c) => (
                  <label key={c.slot_id}>
                    <input type="radio" name="slot" checked={picked === c.slot_id} onChange={() => setSlot(c.slot_id)} style={{ width: 20, height: 20, accentColor: "var(--blue)", flex: "none" }} />
                    <span className="f1"><b className="num" style={{ fontSize: 15 }}>{slotText(c.period.start, c.period.end)}</b><br /><span className="fn">{d.requested_mode === "video" ? "화상 · 보호자가 화상으로 신청했어요" : c.room ? `${c.room} · 대면` : "대면"}</span></span>
                  </label>
                ))}
              </div>
            </OnCard>
          )}
          {recheckHere && review && <button type="button" className="row" style={{ gap: 4, minHeight: 44, width: "fit-content", color: "var(--blue-ink)", fontSize: 14, fontWeight: 700 }} disabled={decide.isPending} onClick={() => check(review, "recheck")}>{ACTION.recheck.label}</button>}
          {mixed.map((r) => {
            const name = MIXED[r.target.work_type], consulting = r.target.work_type === "consultation";
            return (
              <OnCard key={r.id} title={consulting ? "상담 부탁" : "문의"} agent={consulting ? AGENT.schedule : AGENT.reply}>
                {r.request_preview && <p className="q">“{r.request_preview}{r.request_preview.length >= 40 ? "…" : ""}”</p>}
                <div className="bt">
                  <button type="button" className="btn pri" disabled={decide.isPending} onClick={() => check(r, "create_followup", `${name} 요청을 만들었어요`)}>{name}{consulting ? "으로" : "로"} 이어 가기</button>
                  <button type="button" className="btn gray" disabled={decide.isPending} onClick={() => check(r, "confirm", "이어 가지 않기로 했어요")}>이어 가지 않기</button>
                </div>
              </OnCard>
            );
          })}
          {followed.map((id) => <Continued key={id} id={id} state={from && { back: from }} />)}
        </OnSay>}
        {!closed && sourceLine}
        {consult && sentDone && d.request?.id && (
          <Link to={`/teacher/consults/${d.request.id}`} className="card" style={{ flexDirection: "row", alignItems: "center", gap: 10, padding: "12px 14px" }}>
            <span className="f1"><span style={{ display: "block", fontWeight: 700, fontSize: 15 }}>{dropped ? "취소한 상담 보기" : booked ? "확정된 상담 보기" : "상담 보기"}</span><span className="fn" style={{ display: "block" }}>{dropped ? "취소한 이유를 볼 수 있어요" : !booked ? "지금 어디까지 왔는지 볼 수 있어요" : "화상 들어가기, 늦어짐 알리기, 녹음 올리기는 상담 화면에서 해요"}</span></span><Chev />
          </Link>
        )}
        {d.timeline.length > 0 && (
          <details style={{ marginTop: 2 }}>
            <summary className="fn" style={{ listStyle: "none", cursor: "pointer", display: "inline-flex", alignItems: "center", gap: 2, minHeight: 32, fontWeight: 600 }}>처리 과정 {d.timeline.length}단계<span className="chev" style={{ display: "inline-flex" }}><Chev /></span></summary>
            <div className="card flush list" style={{ marginTop: 6 }}>
              {d.timeline.map((t, i) => <div key={t.id ?? i} className="li" style={{ minHeight: 40 }}><span className="cap num" style={{ minWidth: 44, flex: "none" }}>{when(t.created_at)}</span><p className="m" style={{ color: "var(--ink)" }}>{stepText(t)}</p></div>)}
            </div>
          </details>
        )}
        {latest.fresh && <button type="button" className="newmsg" style={{ bottom: barH + 8 }} onClick={() => latest.down(true)}>새 말 보기<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 5v14M6 13l6 6 6-6" /></svg></button>}
      </main>
      <div className="bbar" ref={barRef} style={!sendError && (sent || (closed && !moved && !wrap && !idle)) ? { display: "none" } : undefined}>
        {sent ? null : idle ? (
          <p className="why" style={{ fontWeight: 700 }}>{idle}</p>
        ) : moved ? (
          d.card.next_card_id
            ? <Link to={`/teacher/inbox/${d.card.next_card_id}`} className="b1">새 카드 보기</Link>
            : <p className="why" style={{ fontWeight: 700 }}>새 글을 정리하고 있어요</p>
        ) : wrap ? (
          readAt
            ? <button type="button" className="b1" disabled={busy} onClick={() => quick("decisions", { decision: "complete" }, "처리 완료했어요")}>{busy ? "처리하는 중" : "처리 완료"}</button>
            : <button type="button" className="btn" style={{ width: "100%", height: 52, fontSize: 17 }} onClick={() => setSheet("complete")}>이유 남기고 처리 완료</button>
        ) : closed ? null : judge ? (
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
            <button type="button" className="btn" style={{ height: 52, fontSize: 17 }} disabled={busy} onClick={() => quick("reclassify", { risk_level: "normal", reason: "담임 판단" })}>일반으로</button>
            <button type="button" className="b1" style={{ background: "var(--navy)" }} disabled={busy} onClick={() => setSheet("urgent")}>긴급으로</button>
          </div>
        ) : onHold ? (
          <button type="button" className="b1" disabled={busy} onClick={() => quick("decisions", { decision: "resume" })}>{busy ? "여는 중" : "지금 다시 보기"}</button>
        ) : stuck ? (
          <button type="button" className="b1" disabled={decide.isPending || reviews.isFetching} onClick={() => review && check(review, "recheck")}>{ACTION.recheck.label}</button>
        ) : toCheck ? (
          <div className="row" style={{ gap: 8 }}>{(["recheck", "confirm"] as const).filter((a) => reviewActions(toCheck).includes(a)).map((a) => <button key={a} type="button" className={a === "confirm" || reviewActions(toCheck).length === 1 ? "b1" : "btn gray"} style={{ flex: 1, height: 52 }} disabled={decide.isPending || reviews.isFetching} onClick={() => check(toCheck, a)}>{ACTION[a].label}</button>)}</div>
        ) : choices.length ? (
          <button type="button" className={`b1${picked ? "" : " off"}`} disabled={!picked || busy || reviews.isLoading || mine.isLoading} onClick={book}>{busy ? "확정 중이에요" : "이 시간으로 확정"}</button>
        ) : (
          /* 12/22: 답장은 메신저처럼 아래 입력창에서. AI 초안이 미리 채워져 있고 바로 고쳐 보낸다 */
          <>
          {SHOW_OPTIONAL_FEATURES && d.request?.child_id && d.request.classroom_id && <div className="row" style={{ gap: 10 }}>
            <button type="button" className="btn gray sm" style={{ flex: "none" }} onClick={() => setPhotos(true)}>사진 골라 앨범에 보내기</button>
            {album.card === cardId && <p className="fn num f1" role="status">사진 {album.n}장을 앨범에 보냈어요. 답장은 아직 보내지 않았어요</p>}
            {photos && <Suspense fallback={null}><ReplyPhotos cls={d.request.classroom_id} child={d.request.child_id} childName={child} onClose={() => setPhotos(false)} onSent={(n) => { setPhotos(false); setAlbum({ card: cardId, n }); }} /></Suspense>}
          </div>}
          <div className={`composer${typing ? " on" : ""}`}>
            {originalDraft && <div className="row" style={{ gap: 8, marginBottom: 4 }}>
              {originalDraft && <span className="chip ai">{changed ? "AI 초안 · 고침" : "AI 초안"}</span>}
              {(changed || dropEvidence) && <button type="button" className="cap" style={{ marginLeft: "auto", color: "var(--blue)", fontWeight: 700, background: "none", border: 0, padding: "4px 0", cursor: "pointer", flex: "none" }} onClick={() => { setEdit(null); setEvidenceDraft({ excluded: [], dropAll: false }); }}>처음 초안으로</button>}
              <span className="ag">{AGENT.reply}</span>
            </div>}
            {attachable.length > 0 && (
              <details key={cardId} className="ev-pick" style={{ marginBottom: 6 }}>
                <summary className="cap" style={{ cursor: "pointer", minHeight: 28, display: "inline-flex", alignItems: "center", gap: 2, listStyle: "none", fontWeight: 600 }}>
                  {`함께 보낼 근거 ${keptAttachable.length}개`}{keptAttachable.length === 0 ? " · 답장만 보내요" : ""}
                  <span className="chev" style={{ display: "inline-flex" }}><Chev /></span>
                </summary>
                <div className="chips" style={{ minWidth: 0, maxWidth: "100%", marginTop: 4 }}>
                  {attachable.map((e) => {
                    const out = isExcluded(e.chunk_id);
                    const label = [e.document_title ?? e.title ?? "원 자료", e.location].filter(Boolean).join(" · ");
                    return (
                      <button
                        key={e.chunk_id}
                        type="button"
                        className="chip"
                        aria-pressed={!out}
                        onClick={() => toggleEvidence(e.chunk_id)}
                        style={{ cursor: "pointer", gap: 4, maxWidth: "100%", opacity: out ? 0.5 : 1, textDecoration: out ? "line-through" : "none" }}
                      >
                        <span style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{label}</span>
                        <span aria-hidden="true">{out ? "+" : "×"}</span>
                      </button>
                    );
                  })}
                </div>
              </details>
            )}
            {directed && originalDraft && !changed && <p className="fn" style={{ margin: "0 0 6px" }}>AI는 원장님 지시를 보지 못해요. 답에 들어갔는지 확인해 주세요.</p>}
            {compactDraft && <p className="fn" style={{ margin: "0 0 6px" }}>{did && `${did}. `}내용을 확인하고 보내 주세요.</p>}
            <div className="row" style={{ gap: 8, alignItems: "flex-end" }}>
              <textarea
                aria-label="답장 내용"
                data-nodraft=""
                maxLength={2000}
                rows={1}
                value={draft}
                placeholder="보호자에게 보낼 답장을 적어 주세요"
                ref={grow}
                onFocus={() => setTyping(true)}
                onBlur={() => setTyping(false)}
                onChange={(e) => {
                  const next = e.target.value;
                  if (!next.trim() && draft.trim() && originalDraft.trim() && attachable.length > 0) {
                    setEvidenceDraft({ excluded: attachable.map((x) => x.chunk_id), dropAll: true });
                  }
                  setEdit(next);
                  grow(e.target);
                }}
              />
              {mustEdit ? <button type="button" className="b1 send" onClick={() => barRef.current?.querySelector("textarea")?.focus()}>초안 고쳐 쓰기</button>
              /* 누르는 순간 입력창 포커스가 빠지면 글자판이 내려가며 자리가 움직여 첫 누름이 빗나갔다(12/24 실물 폰). 포커스를 두고 보낸다 */
              : <button type="button" className={`b1 send${draft.trim() ? "" : " off"}`} disabled={!draft.trim() || busy} onMouseDown={(e) => e.preventDefault()} onClick={send}>{busy ? "보내는 중" : "보내기"}</button>}
            </div>
          </div>
          </>
        )}
        {sendError && <Fail>{sendError}</Fail>}
      </div>
    </>
  );
}

