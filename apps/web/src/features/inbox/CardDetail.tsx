import { isNoteReplyDone } from "@/domain/status";
import { showText } from "@/domain/wording";
import { AGENT } from "@/domain/agentNames";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useLocation } from "react-router";
import { directorSpoke, newKey, useAllCards, useCard, useCardAction } from "@/api/cards";
import { useMyConsultation, useReviewList, type StaffReview } from "@/api/reviews";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { Button } from "@/components/Button";
import { ConsultDelay } from "./ConsultDelay";
import { Reassign } from "./Reassign";
import { Icon } from "@/components/Icon";
import { Sheet } from "@/components/Sheet";
import { SkeletonRows, StateView } from "@/components/StateView";
import { Pill, StatusPill, TypeTag } from "@/components/Tags";
import { useToast } from "@/components/Toast";
import { REASON_LABEL, useRuleDecision } from "@/api/memory";
import { CheckLine } from "@/components/AiNote";
import { TYPE_LABEL } from "@/domain/status";
import type { Card, CardAction, RejectionCode, RiskCategory, Role } from "@/domain/types";
import { dayKST, fmtDateTime } from "@/domain/datetime";
import { dateLabel, todayKST } from "@/domain/notes";
import { WARNING } from "@/domain/cardWarnings";
import { turnLine } from "@/domain/turn";
import { BackLink } from "./InboxPage";
import { useSession } from "@/app/session";

/** 서버 카드 종류의 작성 담당. 보고처럼 담당을 특정할 수 없는 종류는 이름을 붙이지 않는다. */
const DRAFT_AGENT = new Map([
  ["reply_draft", AGENT.reply], ["consult_slots", AGENT.schedule],
  ["needs_info", AGENT.schedule], ["daily_note", AGENT.note],
]);

type SheetKind = null | "escalate" | "send" | "reject" | "reject_time" | "hold" | "complete" | "confirm_slot" | "note" | "reclassify";

const Section = ({ title, children }: { title: string; children: ReactNode }) => (
  <section className="grid gap-2">
    <h3 className="px-1 text-sub font-medium text-ink2">{title}</h3>
    {children}
  </section>
);

const TIME_REASONS = { slot_unavailable: "연장반 당번", other: "전화로 충분" };
const REQUEST_REASONS = { privacy: "개인정보 요청", policy: "원 운영 범위 밖", other: "중복 요청" };
const RISK_REASONS = { child_safety: "아이 안전", staff_attack: "교직원 위협", legal_external: "법적·외부기관", privacy_leak: "개인정보 유출" };

function ReasonChips<T extends string>({ options, value, onChange }: {
  options: T[] | Partial<Record<T, string>>; value?: T; onChange: (v: T) => void;
}) {
  const keys = Array.isArray(options) ? options : Object.keys(options) as T[];
  return (
    <div className="flex flex-wrap gap-1.5" role="radiogroup">
      {keys.map((o) => (
        <button key={o} role="radio" aria-checked={value === o} onClick={() => onChange(o)} className={`rounded-full px-3 py-1.5 text-[13px] font-medium transition active:scale-95 ${value === o ? "bg-ink text-card" : "bg-g text-ink hover:bg-fill2"}`}>
          {Array.isArray(options) ? o : options[o]}
        </button>
      ))}
    </div>
  );
}

/**
 * T-02 · D-02 카드 상세. 학부모 원문(흰 칸) · 근거(문서 칩) · AI 초안(파란 칸)을 모양으로 나눈다.
 * 긴급·판단 필요 카드에는 AI 초안 칸이 없다(판단 필요 초안은 서버가 미리 써 두고, 일반으로 다시 분류하면 보인다).
 * 되돌릴 수 없는 행동은 확인 시트를 거친다.
 * 보내기는 5초 동안 되돌릴 수 있고, 실제 요청은 5초 뒤에 보낸다.
 */
export function CardDetail({ id, role, backTo }: { id: string; role: Exclude<Role, "parent">; backTo: string }) {
  const { data: c, isLoading, isFetching, isError, refetch } = useCard(id);
  const { user } = useSession();
  const { state } = useLocation();
  const qc = useQueryClient();
  const act = useCardAction(id, role);
  const toast = useToast();
  const [sheet, setSheet] = useState<SheetKind>(null);
  const [reason, setReason] = useState("");
  const [reasonCode, setReasonCode] = useState<RejectionCode>();
  const [riskCode, setRiskCode] = useState<RiskCategory>();
  const reasons: Partial<Record<RejectionCode, string>> = sheet === "reject_time" ? TIME_REASONS : REQUEST_REASONS;
  const rejection = reasonCode && reasons[reasonCode];
  const [text, setText] = useState("");
  const [draft, setDraft] = useState("");
  const [excluded, setExcluded] = useState<number[]>([]);
  const [dropAll, setDropAll] = useState(false);
  const reopened = !!c?.previousText && !c?.draft;
  /* 같은 문장을 제목, 원문, 요약에서 되풀이하지 않는다 */
  const showOriginal = showText(c?.original, role === "director" ? c?.title : undefined);
  /* 긴급 카드의 summary는 "긴급" 두 글자라 위의 긴급 칸과 같은 말이다 */
  const showSummary = c?.risk !== "urgent" && showText(c?.summary, c?.original, c?.title);
  const [slot, setSlot] = useState("");
  const [pendingSend, setPendingSend] = useState(false);
  const key = useRef(newKey());
  const sendTimer = useRef<number>(0);
  const busy = useRef(false); /* 같은 순간 두 번 눌려도 요청은 한 번만 보낸다 */
  const draftKey = `yuchion.cardDraft.${id}`;
  const answer = useRef<HTMLTextAreaElement>(null);

  const base = useRef<string | undefined>(undefined); /* 지금 입력칸이 시작한 서버 초안 */
  const [newer, setNewer] = useState(false);
  /* 카드를 열어 둔 채 새 AI 초안이 오면: 손대지 않았으면 바로 바꾸고, 고치던 중이면 바꿀지 묻는다 */
  useEffect(() => {
    if (!c || base.current === undefined || c.draft === base.current) return;
    if (draft === base.current && excluded.length === 0 && !dropAll) { setDraft(c.draft ?? ""); base.current = c.draft; } else setNewer(true);
  }, [c?.draft]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (c) {
      base.current = c.draft;
      setNewer(false);
      /* 고치다 나간 초안과 뺀 근거가 있으면 함께 되살린다. 그사이 AI 초안이 새로 왔으면 쓰던 글을 두고 바꿀지 묻는다 */
      let saved = c.draft ?? "";
      let savedExcluded: number[] = [];
      let savedDropAll = false;
      if (!["sent_or_booked", "completed", "rejected"].includes(c.status)) {
        try {
          const v = JSON.parse(localStorage.getItem(draftKey) ?? "null");
          if (v && typeof v.text === "string") {
            saved = v.text;
            if (v.base !== (c.draft ?? "") && v.text !== c.draft) { base.current = v.base; setNewer(true); }
          }
          if (v && Array.isArray(v.excluded)) {
            savedExcluded = v.excluded.filter((x: unknown): x is number => typeof x === "number");
          }
          if (v && v.dropAll === true) savedDropAll = true;
        } catch { /* 저장이 막혀도 서버 초안으로 시작 */ }
      }
      setDraft(saved);
      setExcluded(savedExcluded);
      setDropAll(savedDropAll);
      setSlot(c.slots?.find((s) => s.picked)?.id ?? "");
    }
  }, [c?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  /* 되돌리기 시간(5초) 안에 화면을 나가도 예약한 보내기는 바로 보낸다(예전엔 타이머가 지워져 안 보내졌다) */
  const flush = useRef<(() => void) | null>(null);
  useEffect(() => () => { window.clearTimeout(sendTimer.current); flush.current?.(); }, []);

  const director = role === "director";
  const directorReply = director && c?.kind === "reply_draft" && c.assignee?.id === user?.id;
  const reviewConsult = !director && c?.kind === "consult_slots" && c.risk === "judge"
    && (c.hasDispatch || state?.reviewCard === id);
  /* 원장이 남의 글을 읽는 화면. 담임이 할 일("직접 답을 써 주세요")을 원장에게 시키지 않는다 */
  const reading = director && !directorReply;
  /* 급한지 못 정해 올라온 보고는 원장이 정해야 담임이 답할 수 있다. 지시보다 먼저 고르게 한다 */
  const judging = reading && c?.kind === "director_report" && c.risk === "judge" && c.status === "escalated" && !c.closed;
  /* 상담을 잡은 뒤 보호자가 이어 쓴 글이면 예약은 두고 지시나 담당 정하기를 할 수 있다(서버 규칙 after_booking) */
  const active = c && (c.afterBooking || !isNoteReplyDone(c.status));
  const checking = reviewConsult && !!active;
  const reviews = useReviewList(checking ? id : false);
  const mine = useMyConsultation(checking ? id : undefined, c?.version);
  const loading = isFetching || reviews.isFetching || mine.isFetching;
  const pending = reviews.data?.filter((r) => r.target.card_id === id);
  const released = c?.hasDispatch ? c.riskReleased : state?.confirmed === true && state?.reviewCard === id;
  const reviewed = checking && !loading && reviews.isSuccess && mine.isSuccess && mine.data !== null
    && !pending?.length && released;
  const resume = reviewed && c?.status === "on_hold";
  const ready = reviewed && c?.status === "awaiting_review" && (mine.data ?? 0) > 0 && mine.data === c.slots?.length;
  const refresh = useCallback(() => {
    void qc.invalidateQueries({ queryKey: ["cards", "detail", id] });
  }, [id, qc]);
  useEffect(() => {
    if (!checking) return;
    window.addEventListener("focus", refresh);
    return () => window.removeEventListener("focus", refresh);
  }, [checking, refresh]);
  useEffect(() => {
    if (ready && !c?.slots?.some((s) => s.id === slot)) setSlot(c?.slots?.[0]?.id ?? "");
  }, [ready, c?.slots, slot]);
  useEffect(() => {
    if (reviewConsult && !ready) setSheet(null);
  }, [reviewConsult, ready]);

  if (isLoading) return <SkeletonRows n={4} />;
  if (isError || !c) return <StateView kind="error" audience="staff" title="카드를 불러오지 못했어요" action={{ label: "다시 시도", run: () => refetch() }} />;

  // 상담 needs_info는 서버 public_kind에서 reply_draft로 바뀌므로 기존 요청 유형도 함께 본다.
  const draftAgent = c.type === "consultation" && c.kind === "reply_draft" ? AGENT.schedule : DRAFT_AGENT.get(c.kind ?? "");
  const draftLabel = draftAgent ? `${draftAgent} 초안` : "초안";

  const open = (k: SheetKind) => {
    key.current = newKey();
    setReason("");
    setReasonCode(undefined);
    setRiskCode(undefined);
    setText(k === "note" ? c?.directorNote ?? "" : ""); /* 고칠 때는 앞서 남긴 지시에서 이어 쓴다 */
    setSheet(k);
  };
  /** 실패 처리: 판 충돌·이미 처리됨은 최신 상세를 다시 불러오고, 그 밖의 실패는 다시 시도를 준다 */
  const fail = (error: unknown, retry: () => void, sending = false) => {
    if (reviewConsult) {
      setSheet(null);
      refresh();
      toast({ kind: "error", title: "상담을 처리하지 못했어요", sub: "최신 담당자와 검토 상태를 확인해 주세요." });
      return;
    }
    if (error instanceof ApiError && (error.code === "CARD_VERSION_CONFLICT" || error.code === "ALREADY_DECIDED")) {
      if (sheet !== "note") setSheet(null); /* 원장이 쓰던 말은 그대로 두고 다시 누르게 한다 */
      qc.invalidateQueries({ queryKey: ["cards"] });
      const spoke = director ? undefined : directorSpoke(error);
      if (spoke) return toast({ kind: "error", title: "원장님이 말을 남겼어요", sub: "새로 불러왔어요.\n읽어 보고 다시 눌러 주세요" });
      toast({ kind: "error", title: error.code === "ALREADY_DECIDED" ? "이미 처리된 카드예요" : "카드가 방금 바뀌었어요", sub: "최신 내용으로 다시 불러왔어요.\n확인하고 다시 처리해 주세요" });
      return;
    }
    /* 안 고친 초안처럼 서버 규칙으로 막힌 답은 다시 눌러도 막힌다. 다시 시도 대신 고쳐 쓰는 칸으로 보낸다 */
    if (sending && error instanceof ApiError && error.code === "INVALID_TRANSITION") {
      refresh();
      toast({ kind: "error", title: "이대로는 보낼 수 없어요", sub: "확인한 내용으로 고쳐 쓰면 보낼 수 있어요", action: { label: "고쳐 쓰기", run: editNow } });
      return;
    }
    /* 끝난 글처럼 다시 눌러도 안 되는 것은 서버가 준 까닭을 그대로 알린다 */
    if (sheet === "note" && error instanceof ApiError && error.code === "INVALID_TRANSITION") {
      setSheet(null);
      qc.invalidateQueries({ queryKey: ["cards"] });
      toast({ kind: "error", title: "말을 남기지 못했어요", sub: error.message });
      return;
    }
    toast({ kind: "error", title: "처리하지 못했어요", sub: error instanceof ApiError ? "서버에서 처리하지 못했어요.\n잠시 뒤 다시 눌러 주세요" : "연결을 확인하고 다시 눌러 주세요", action: { label: "다시 시도", run: retry } });
  };
  const editNow = () => { answer.current?.focus(); answer.current?.scrollIntoView({ block: "center" }); };
  const attachable = c.sources.filter((s): s is typeof s & { chunkId: number } => typeof s.chunkId === "number" && s.parentVisible === true);
  const excludedSet = new Set(excluded);
  const isExcluded = (chunkId: number) => dropAll || excludedSet.has(chunkId);
  const keptAttachable = attachable.filter((s) => !isExcluded(s.chunkId));
  const dropEvidence = (dropAll && attachable.length > 0) || (excluded.length > 0 && keptAttachable.length < attachable.length);
  const persistDraft = (nextText: string, nextExcluded: number[], nextDropAll: boolean) => {
    try {
      if (nextText === (c.draft ?? "") && nextExcluded.length === 0 && !nextDropAll) {
        localStorage.removeItem(draftKey);
      } else {
        localStorage.setItem(draftKey, JSON.stringify({
          base: base.current ?? c.draft ?? "",
          text: nextText,
          ...(nextExcluded.length > 0 ? { excluded: nextExcluded } : {}),
          ...(nextDropAll ? { dropAll: true } : {}),
        }));
      }
    } catch { /* 이번 화면에서만 유지 */ }
  };
  const toggleEvidence = (chunkId: number) => {
    const nextExcluded = dropAll
      ? attachable.filter((s) => s.chunkId !== chunkId).map((s) => s.chunkId)
      : excluded.includes(chunkId) ? excluded.filter((x) => x !== chunkId) : [...excluded, chunkId];
    setExcluded(nextExcluded);
    setDropAll(false);
    persistDraft(draft, nextExcluded, false);
  };
  const editDraft = (v: string) => {
    let nextExcluded = excluded;
    let nextDropAll = dropAll;
    if (!v.trim() && draft.trim() && (c.draft ?? "").trim() && attachable.length > 0) {
      nextExcluded = attachable.map((s) => s.chunkId);
      nextDropAll = true;
      setExcluded(nextExcluded);
      setDropAll(true);
    }
    setDraft(v);
    persistDraft(v, nextExcluded, nextDropAll);
  };
  const run = (body: CardAction, ok: { title: string; sub?: string }) => {
    if (busy.current || (reviewConsult && !(body.action === "resume" ? resume : ready))) return;
    busy.current = true;
    act.mutate(
      { body, card: c, key: key.current },
      {
        onSettled: () => { busy.current = false; },
        onSuccess: () => {
          try { localStorage.removeItem(draftKey); } catch { /* 무시 */ }
          setExcluded([]);
          setDropAll(false);
          setSheet(null);
          toast({ kind: "ok", ...ok });
        },
        onError: (error) => fail(error, () => run(body, ok)),
      },
    );
  };
  const send = () => {
    if (pendingSend) return;
    setSheet(null);
    setPendingSend(true);
    const body: CardAction = { action: "approve_send", draft, ...(dropEvidence ? { evidenceChunkIds: keptAttachable.map((s) => s.chunkId) } : {}) };
    const k = key.current;
    const go = () => {
      flush.current = null;
      act.mutate({ body, card: c, key: k }, { onSuccess: () => { try { localStorage.removeItem(draftKey); } catch { /* 무시 */ } setExcluded([]); setDropAll(false); toast({ kind: "ok", title: "보냈어요", sub: `${c.guardianName}에게` }); }, onError: (e) => fail(e, () => send(), true), onSettled: () => setPendingSend(false) });
    };
    flush.current = go;
    sendTimer.current = window.setTimeout(go, 5000);
    toast({
      kind: "undo",
      title: "5초 뒤에 보내요",
      sub: `${c.guardianName}에게`,
      action: {
        label: "되돌리기",
        run: () => {
          window.clearTimeout(sendTimer.current);
          flush.current = null;
          setPendingSend(false);
          toast({ kind: "ok", title: "되돌렸어요", sub: "보내기를 취소했어요" });
        },
      },
    });
  };

  const isOpen = active || (!reviewConsult && (c.parentConfirmedAt || c.type === "complaint") && c.status === "sent_or_booked");
  /* 상담을 잡은 뒤 담임이 반에서 빠져 '미배정'이 된 카드. 원장은 맡을 선생님만 정한다 */
  const unowned = director && c.kind === "consult_slots" && c.status === "sent_or_booked" && !c.assignee;
  /* 원장 보고 카드는 원장만 처리한다(API 결정 403). 교사는 내용만 본다 */
  const reportOnly = !director && c?.kind === "director_report";
  const holdDates = [1, 2, 7].map((days) => dayKST(Date.now() + days * 86400_000));

  return (
    <article className="mx-auto grid max-w-[720px] gap-5 px-4 pb-40 pt-[max(8px,env(safe-area-inset-top))] lg:px-8 lg:pt-4">
      <div>
        <div className="flex min-h-[52px] items-center"><BackLink to={backTo} /></div>
      {!director ? (
        /* 캔버스 V2T13: 제목 = 아이 · 종류, 아래 = 보낸 분 · 지금 상태. 칩 줄은 두지 않는다 */
        <header className="grid gap-1">
          <h1 className="[overflow-wrap:anywhere] text-large-title font-bold tracking-[-0.01em]">{[c.childName, c.kind === "rule_proposal" ? "규칙 제안" : TYPE_LABEL[c.type]].filter(Boolean).join(" · ")}</h1>
          <p className="text-sub text-ink2">{[c.requesterName, c.status === "awaiting_review" ? "확인 필요" : isOpen || unowned ? "진행 중" : "끝남"].filter(Boolean).join(" · ")}</p>
          {c.sourceNote && (
            <p className="text-sub text-ink2">
              {dateLabel(c.sourceNote.note_date)} 알림장에 대한 답장
              {c.sourceNote.note_date === todayKST() && <> · <Link to={`/teacher/notes/${c.sourceNote.note_id}`} className="font-semibold text-accent-ink">알림장 보기</Link></>}
            </p>
          )}
        </header>
      ) : (
      <header className="grid gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <TypeTag type={c.type} />
          {c.cancelled ? <Pill>상담 취소됨</Pill> : <StatusPill status={c.status} role="staff" />}
          {c.messages?.some((m) => m.from === "ai") && <Pill tone="wait">바로 안내함</Pill>}
          {c.risk === "urgent" && <Pill tone="urgent">긴급 · {c.urgentReason}</Pill>}
          {c.risk === "judge" && <Pill tone="action">판단 필요</Pill>}
          {c.repeatCount && c.repeatCount >= 3 && <Pill tone="action">반복 {c.repeatCount}번째 · 30일</Pill>}
          {c.escalated && c.status !== "escalated" && <Pill>원장 보고</Pill>}
          {c.check?.passed && <Pill tone="done">검사 통과</Pill>}
          {c.check && !c.check.passed && <Pill tone="action">검사 확인 필요</Pill>}
          {c.noEvidence && !c.warnings?.length && <Pill tone="action">근거 없음</Pill>}
        </div>
        <h1 className="[overflow-wrap:anywhere] text-large-title font-bold tracking-[-0.01em]">{c.title}</h1>
        {c.sourceNote && (
          <p className="text-sub text-ink2">
            {dateLabel(c.sourceNote.note_date)} 알림장에 대한 답장
          </p>
        )}
        {[c.className, c.childName, c.requesterName].filter(Boolean).length > 0 && (
          <p className="text-sub text-ink2">{[c.className, c.childName, c.requesterName].filter(Boolean).join(" · ")}</p>
        )}
      </header>
      )}
      </div>

      {!director && c.type === "consultation" && c.status === "sent_or_booked" && c.requestId !== "-" && <ConsultDelay requestId={c.requestId} />}

      {c.escalationNote && <section aria-label="원장님께 물은 말" className="grid gap-2 rounded-2xl bg-g px-4 py-3">
        <h3 className="text-sub font-medium text-ink2">원장님께 물은 말</h3>
        <p className="whitespace-pre-wrap text-callout text-ink [overflow-wrap:anywhere]">{c.escalationNote.text}</p>
        <p className="text-caption text-ink2">{c.escalationNote.by.display_name} · {fmtDateTime(c.escalationNote.at)}</p>
      </section>}
      {reportOnly && (
        <p className="rounded-2xl bg-lav-tint px-4 py-3 text-callout text-ink">원장님께 보고한 카드예요. 원장님이 확인한 뒤 이어서 처리돼요. 보호자에게 보낼 답은 같은 요청의 답장 카드에서 써 주세요.</p>
      )}

      {c.risk === "urgent" && (
        <div className="flex gap-2.5 rounded-2xl bg-ink px-4 py-3 text-card">
          <Icon name="urgent" className="mt-0.5 size-5" />
          <p className="text-[14px]">
            <b>긴급 · {c.urgentReason}</b>
            {c.riskReason && <><br />{c.riskReason}</>}
            <br />
            초안 없이 바로 올라온 카드예요.{!director && " 원장님께도 함께 알렸어요."}
          </p>
        </div>
      )}
      {c.risk === "judge" && (
        <div className="flex gap-2.5 rounded-2xl bg-tint px-4 py-3 text-accent-ink">
          <Icon name="urgent" className="mt-0.5 size-5" />
          <p className="text-[14px]">
            <b>{reviewConsult ? "AI 판단 근거" : "분류 확인 필요"}</b>
            <br />
            {/* 슈퍼바이저 에이전트가 준 이유 한 줄이 있으면 그 문장, 없으면 예전 기본 문구 */}
            {reviewConsult ? c.riskReason || "AI 판단이 확실하지 않아 선생님 확인이 필요해요" : (
              <>{c.riskReason ? `${c.riskReason.replace(/[\s.!?]+$/, "")}.` : "AI가 급한 일인지 정하지 못했어요."} {reading && !judging ? "담임이 일반인지 긴급인지 정해요." : "일반이나 긴급으로 다시 분류해 주세요."}</>
            )}
          </p>
        </div>
      )}

      {c.kind === "rule_proposal" && c.rule && (
        <Section title="AI 답변 규칙 제안">
          <p className="px-1 text-sub text-ink2">선생님이 ‘{REASON_LABEL[c.rule.reasonCode] ?? c.rule.reasonCode}’로 답변 초안을 여러 번 거절했어요. 같은 문제가 반복되지 않도록 AI가 제안했어요.</p>
          <div className="rounded-2xl bg-lav-tint px-4 py-3.5">
            <b className="block text-caption font-bold text-lav">AI가 다음 초안에 참고할 내용</b>
            <p className="mt-1 text-[15px] leading-relaxed">{c.rule.text}</p>
          </div>
          <p className="px-1 text-sub text-ink2">켜면 앞으로 비슷한 답변 초안을 만들 때 참고해요. 학부모에게 답변을 자동으로 보내지는 않아요.</p>
        </Section>
      )}
      {c.kind === "rule_proposal" ? null : c.messages && c.messages.length > 1 ? (
        <Section title="주고받은 글">
          <ul className="grid gap-2" aria-label="주고받은 글">
            {c.messages.map((m) => (
              <li key={m.id} className={`max-w-[88%] rounded-2xl px-3.5 py-2.5 text-callout ${m.from === "teacher" ? "ml-auto rounded-br-sm bg-brand-fill text-on-brand" : m.from === "ai" ? "rounded-bl-sm bg-lav-tint" : m.from === "system" ? "rounded-bl-sm bg-fill" : "rounded-bl-sm bg-card shadow-card"}`}>
                <span className="mb-0.5 block text-caption font-semibold opacity-70">{m.from === "parent" ? "학부모" : m.from === "teacher" ? m.author ?? "선생님" : m.from === "ai" ? "바로 안내 · 정해진 문구" : "시스템"}</span>
                <span className="whitespace-pre-line break-keep [overflow-wrap:anywhere]">{m.body}</span>
              </li>
            ))}
          </ul>
          {showSummary && <p className="px-1 text-sub text-ink2 [overflow-wrap:anywhere]">요청 내용: {c.summary}</p>}
        </Section>
      ) : (
        <>
          {showOriginal && (
            <div className="grid gap-1">
              <blockquote className="max-w-[88%] [overflow-wrap:anywhere] rounded-2xl rounded-bl-sm bg-card px-4 py-3 text-[15px] leading-relaxed shadow-card">{c.original}</blockquote>
              <p className="px-1 text-caption text-ink2">{[c.childName, c.requesterName ?? c.guardianName].filter(Boolean).join(" ")}</p>
            </div>
          )}
          {showSummary && <p className="px-1 text-sub text-ink2 [overflow-wrap:anywhere]">요청 내용: {c.summary}</p>}
        </>
      )}
      {/* 12/18 성주·캔버스 V2T13: 맨 위는 맡은 AI가 '확인할 것' 한 문장. 나머지 경고는 같은 칸 아래 작은 줄, AI 과정은 맨 아래 처리 기록 */}
      {!reportOnly && c.kind !== "rule_proposal" && c.risk !== "urgent" && isOpen && (() => {
        if (reading && c.closed) return null;
        const issues = [...(reading ? [] : c.warnings ?? []).map((w) => WARNING[w] ?? w), ...(c.check && !c.check.passed ? c.check.issues ?? [] : [])];
        const who = c.type === "consultation" ? AGENT.schedule : AGENT.reply;
        const line = issues[0] ?? (reading ? (c.slots ? "보호자가 고른 시간 중 하나를 담임이 정해요." : !c.draft ? "근거 자료를 찾지 못해 담임이 직접 답을 써요." : "담임이 초안을 확인하고 보내요.") : c.slots ? "보호자가 고른 시간 중 하나를 확정해 주세요." : !c.draft ? "근거 자료를 찾지 못했어요. 직접 답을 써 주세요." : "초안이 근거와 맞는지 확인하고 보내 주세요.");
        return (
          <CheckLine who={who} more={issues.length > 1 ? <ul className="mt-1.5 grid gap-1 text-footnote text-ink2">{issues.slice(1).map((t) => <li key={t}>· {t}</li>)}</ul> : undefined}>
            {line}
          </CheckLine>
        );
      })()}
      {!director && isOpen && c.teacherNote && (
        /* 12/23 성주 C안: 새 받은함과 같은 묶음 상자(이유 제목 + 메모 + 확인 전 안내) */
        <div className="grid gap-1 rounded-2xl border border-[color-mix(in_srgb,var(--lav)_32%,transparent)] bg-card px-4 py-3">
          <p className="text-callout font-bold text-[var(--lav)]">{(c.check && !c.check.passed && c.check.issues?.[0] ? c.check.issues[0].replace(/^[^:]{1,8}:\s*/, "") : "AI 메모").replace(/[.。]\s*$/, "")}</p>
          <p className="whitespace-pre-line text-callout text-ink text-pretty">{c.teacherNote}</p>
          <p className="mt-1 text-footnote text-ink2">AI 메모 · 확인 전이에요. 보호자에게는 보이지 않아요.</p>
        </div>
      )}

      {reopened && (
        <Section title="지난 답">
          <p className="rounded-2xl bg-g px-4 py-3 text-[14.5px] text-ink2">{c.previousText}</p>
          <p className="px-1 text-sub text-ink2">학부모가 글을 더 남겨서 카드가 다시 열렸어요. 새 답을 써 주세요.</p>
        </Section>
      )}

      {c.sources.length > 0 && !(c.risk === "normal" && !!c.draft) && (
        <Section title="근거">
          <div className="flex flex-wrap gap-1.5">
            {c.sources.map((s) => (
              <span key={s.doc} className={`inline-flex items-center gap-1.5 rounded-[10px] bg-card px-2.5 py-1.5 text-[12.5px] font-medium ${s.old ? "text-ink3 line-through" : ""}`}>
                <Icon name="document" className="size-3.5 text-accent" />
                {s.doc} · {s.where} · {s.effective.slice(5).replace("-", "/")} 적용
              </span>
            ))}
          </div>
          {c.check?.note && <p className="px-1 text-sub text-ink2">{c.check.note}</p>}
        </Section>
      )}

      {c.slots && (
        <Section title={reviewConsult && !ready ? "학부모가 고른 시간" : "학부모가 고른 시간, 하나를 확정해 주세요"}>
          <div className="overflow-hidden rounded-2xl bg-card" role="radiogroup">
            {c.slots
              .filter((s) => s.picked)
              .map((s) => (
                <label key={s.id} className="flex cursor-pointer items-center gap-3 border-b border-sep px-4 py-3 last:border-0">
                  <input type="radio" name="slot" className="size-5 accent-[var(--accent)]" checked={slot === s.id} onChange={() => setSlot(s.id)} disabled={director || !isOpen || (reviewConsult && !ready)} />
                  <b className="text-[14.5px]">{s.at}</b>
                  <span className="text-sub text-ink2">{s.mode}</span>
                </label>
              ))}
          </div>
        </Section>
      )}

      {c.risk === "normal" && !!c.draft && (
        <div className="grid gap-1.5">
          <div className="ml-auto grid w-[92%] gap-1.5 rounded-2xl rounded-br-sm border-[1.5px] border-lav bg-card px-4 py-3">
            <span className="text-footnote font-bold text-lav">{reading && active && !c.closed ? "AI 초안 · 아직 안 보냈어요" : c.status === "awaiting_review" || c.status === "escalated" ? "AI 초안 · 고칠 수 있어요" : "보낸 답"}</span>
            {newer && isOpen && !reading && c.status !== "sent_or_booked" && (
              <p className="flex items-center justify-between gap-2 rounded-lg bg-card px-2.5 py-1.5 text-footnote">
                {draftAgent ? `${draftAgent}가 새 초안을 썼어요` : "새 초안이 도착했어요"}
                <button type="button" onClick={() => { base.current = c.draft; setNewer(false); setExcluded([]); setDropAll(false); setDraft(c.draft ?? ""); try { localStorage.removeItem(draftKey); } catch { /* 무시 */ } }} className="font-semibold text-accent-ink">새 초안으로 바꾸기</button>
              </p>
            )}
            {isOpen && !reading && c.status !== "sent_or_booked" ? (
              <textarea ref={answer} data-nodraft="" value={draft} onChange={(e) => editDraft(e.target.value)} rows={4} className="w-full resize-y bg-transparent text-[15px] leading-relaxed outline-none" aria-label={`${draftLabel} 고치기`} />
            ) : (
              <p className="text-[15px] leading-relaxed">{c.draft}</p>
            )}
          </div>
          {c.sources.length > 0 && (
            <div className="flex flex-wrap justify-end gap-1.5">
              {c.sources.map((s) => (
                <span key={s.doc} className={`inline-flex h-7 items-center rounded-md bg-card px-2.5 text-footnote font-semibold ${s.old ? "text-ink3 line-through" : "text-ink"}`}>{s.doc}{s.effective ? ` · ${s.effective.slice(5).replace("-", "/")}` : ""}</span>
              ))}
            </div>
          )}
        </div>
      )}
      {/* AI 초안이 없으면(긴급·근거 없음·검사 실패·다시 열림 모두) 직접 답 칸을 연다. 예전엔 '근거 없음' 표시가 없으면 답 칸이 안 보여 보내기가 잠긴 채 막혔다 */}
      {(c.risk === "urgent" || !c.draft || reopened) && c.kind !== "rule_proposal" && !c.slots && isOpen && (!director || directorReply) && !reviewConsult && (
        <Section title={reopened ? "새 답 쓰기" : "직접 답 쓰기"}>
          <textarea ref={answer} data-nodraft="" value={draft} onChange={(e) => editDraft(e.target.value)} rows={4} placeholder={reopened ? "보호자의 새 글에 대한 답을 써 주세요" : c.noEvidence ? "자료에서 근거를 찾지 못했어요. 확인한 내용을 직접 써 주세요" : "확인한 내용을 직접 써 주세요"} className="rounded-2xl border-[1.5px] border-transparent bg-card px-4 py-3 text-[15px] outline-none focus:border-accent focus:shadow-[0_0_0_4px_var(--tint)]" />
        </Section>
      )}

      {c.directorNote && (
        <Section title="원장님 지시">
          <p className="rounded-2xl bg-lav-tint px-4 py-3 text-[14.5px] text-ink">{c.directorNote}</p>
        </Section>
      )}

      {/* 캔버스 V2T13: 처리 기록은 맨 아래 접은 카드 하나. AI가 한 일(감독·답변·스케줄 AI)도 여기서 순서대로 본다 */}
      {c.history.length > 0 && (
        <details className="group rounded-2xl bg-card px-4 shadow-card">
          <summary className="flex min-h-12 cursor-pointer list-none items-center justify-between text-callout font-bold [&::-webkit-details-marker]:hidden">
            처리 기록
            <span className="text-footnote font-medium text-ink3 group-open:hidden">펼치기 ›</span>
            <span className="hidden text-footnote font-medium text-ink3 group-open:inline">접기</span>
          </summary>
          <ol className="grid gap-1.5 pb-3 text-footnote text-ink2">
            {c.history.map((h, i) => (
              <li key={i} className="grid grid-cols-[72px_1fr] gap-2">
                <b className={h.actorType === "agent" ? "text-lav" : "text-ink"}>{h.who}</b>
                <span>{h.what} · {fmtDateTime(h.at)}</span>
              </li>
            ))}
          </ol>
        </details>
      )}

      {/* 아래 고정 행동 칸 */}
      {(isOpen || unowned || (reading && c.requestId !== "-")) && !reportOnly && !(reading && c.kind === "rule_proposal") && (
        <div data-bottom-bar className={`glass fixed inset-x-0 z-20 bottom-[calc(64px+env(safe-area-inset-bottom))] bg-bar px-4 pb-[calc(12px+var(--tab-lift,0px))] pt-3 shadow-[0_-1px_0_var(--sep)] backdrop-blur-xl backdrop-saturate-[1.8] lg:sticky lg:bottom-4 lg:mx-0 lg:rounded-2xl lg:shadow-[0_8px_30px_rgba(11,31,58,.12),0_0_0_.5px_var(--sep)]`}>
          <div className="mx-auto grid max-w-[720px] gap-2">
            {unowned ? <Reassign c={c} /> : reading && !judging ? <DirectorActions c={c} open={open} /> : reviewConsult && !resume
              ? <ReviewedConsultation loading={loading} failed={reviews.isError || mine.isError}
                  pending={pending ?? []} count={mine.data} refresh={refresh} ready={ready}>
                  <ConsultActions open={open} slot={slot} />
                </ReviewedConsultation>
              : <TeacherActions c={c} open={open} draft={draft} editNow={editNow} slot={slot} pending={pendingSend || act.isPending} run={run} directorReply={director} />}
          </div>
        </div>
      )}

      {/* 확인 시트들 */}
      <Sheet open={sheet === "escalate"} onClose={() => setSheet(null)} title="원장님께 보고">
        <label className="text-sub text-ink2">원장님께 물을 말 (선택)
          <textarea aria-label="원장님께 물을 말" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} rows={3} className="mt-2 w-full rounded-xl bg-g px-3.5 py-3 text-[15px] outline-none" />
        </label>
        <p className="text-caption text-ink2">보호자에게는 보이지 않아요.</p>
        <Button loading={act.isPending} onClick={() => run({ action: "escalate", reason: reason.trim() || undefined }, { title: "원장님께 올렸어요" })}>보고하기</Button>
        <Button variant="plain" size="sm" onClick={() => setSheet(null)}>닫기</Button>
      </Sheet>
      <Sheet open={sheet === "send"} onClose={() => setSheet(null)} title={c.groupedCount ? `${c.groupedCount}명에게 보낼까요?` : "이 답을 보낼까요?"}>
        <div className="overflow-hidden rounded-xl bg-g text-[14px]">
          <div className="flex justify-between border-b border-sep px-3.5 py-2.5 last:border-0"><span className="text-ink2">받는 사람</span><b>{c.guardianName}</b></div>
          {attachable.length > 0 && (
            <div className="grid gap-1.5 px-3.5 py-2.5">
              <span className="text-ink2">{keptAttachable.length > 0 ? "함께 보낼 근거" : "근거 없이 답장만 보내요"}</span>
              <div className="flex flex-wrap gap-1.5">
                {attachable.map((s) => {
                  const out = isExcluded(s.chunkId);
                  return (
                    <button
                      key={s.chunkId}
                      type="button"
                      aria-pressed={!out}
                      onClick={() => toggleEvidence(s.chunkId)}
                      className={`inline-flex h-7 items-center gap-1 rounded-md bg-card px-2.5 text-footnote font-semibold ${out ? "text-ink3 line-through" : "text-ink"}`}
                    >
                      {s.doc}{s.where ? ` · ${s.where}` : ""}{out ? " +" : " ×"}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>
        <p className="rounded-xl bg-g px-3.5 py-3 text-[14px] leading-relaxed">{draft}</p>
        <p className="text-sub text-ink2">보낸 뒤 5초 안에는 되돌릴 수 있어요.</p>
        <Button onClick={send} lockedReason={draft.trim().length < 2 ? "보낼 답을 써 주세요" : undefined}>보내기</Button>
        <Button variant="plain" size="sm" onClick={() => setSheet(null)}>취소</Button>
      </Sheet>

      {/* 상담: '시간 거절'은 이유를 남기고 새 시간을 받는다(reject), '상담 거절'은 상담 자체를 받지 않는다(dismiss, 이유가 학부모에게 보임) */}
      <Sheet open={sheet === "reject_time"} onClose={() => setSheet(null)} title="이 시간을 거절할까요?">
        <p className="text-sub text-ink2">고른 이유는 다음 시간 제안에 반영돼요. 학부모가 새 시간을 다시 골라요.</p>
        <ReasonChips<RejectionCode> options={TIME_REASONS} value={reasonCode} onChange={setReasonCode} />
        <Button variant="danger" loading={act.isPending} lockedReason={rejection ? undefined : "이유를 고르면 거절할 수 있어요"} onClick={() => reasonCode && rejection && run({ action: "reject_time", reasonCode, reason: rejection }, { title: "시간을 거절했어요", sub: rejection })}>거절하기</Button>
        <Button variant="plain" size="sm" onClick={() => setSheet(null)}>취소</Button>
      </Sheet>

      <Sheet open={sheet === "reject"} onClose={() => setSheet(null)} title={c.type === "consultation" ? "이 상담을 거절할까요?" : "이 요청을 거절할까요?"}>
        <p className="text-sub text-ink2">{c.type === "consultation" ? "상담을 받지 않는 경우예요. 고른 이유가 학부모에게 보여요." : "고른 이유가 학부모에게 함께 전달돼요."}</p>
        <ReasonChips<RejectionCode> options={REQUEST_REASONS} value={reasonCode} onChange={setReasonCode} />
        <Button variant="danger" loading={act.isPending} lockedReason={rejection ? undefined : "이유를 고르면 거절할 수 있어요"} onClick={() => reasonCode && rejection && run({ action: "reject", reasonCode, reason: rejection }, { title: "거절했어요", sub: rejection })}>거절하기</Button>
        <Button variant="plain" size="sm" onClick={() => setSheet(null)}>취소</Button>
      </Sheet>

      <Sheet open={sheet === "hold"} onClose={() => setSheet(null)} title="언제까지 보류할까요?">
        <p className="text-sub text-ink2">학부모에게는 예정일만 보이고, 이유는 교직원끼리만 봐요.</p>
        <ReasonChips options={["원장님 확인 필요", "자료 확인 중", "학부모 통화 예정"]} value={reason} onChange={setReason} />
        <ReasonChips options={holdDates} value={text} onChange={setText} />
        <Button loading={act.isPending} lockedReason={reason && text ? undefined : "이유와 예정일을 골라 주세요"} onClick={() => run({ action: "hold", reason, until: text }, { title: "보류했어요", sub: `${text}까지` })}>보류하기</Button>
        <Button variant="plain" size="sm" onClick={() => setSheet(null)}>취소</Button>
      </Sheet>

      <Sheet open={sheet === "complete"} onClose={() => setSheet(null)} title="이 민원을 완료할까요?">
        <p className="text-sub text-ink2">학부모가 {c.parentConfirmedAt ? "확인했어요" : "아직 확인하지 않았어요"}. 완료하면 학부모 화면에 '완료'로 보여요.</p>
        {!c.parentConfirmedAt && <textarea value={reason} onChange={(e) => setReason(e.target.value)} rows={3} placeholder="학부모 확인 전 완료하는 이유" className="rounded-xl bg-g px-3.5 py-3 text-[15px] outline-none" />}
        <Button loading={act.isPending} lockedReason={!c.parentConfirmedAt && !reason.trim() ? "완료 이유를 적어 주세요" : undefined} onClick={() => run({ action: "complete", reason: reason.trim() || undefined }, { title: "처리 완료했어요", sub: "완료 필터로 옮겼어요" })}>처리 완료</Button>
        <Button variant="plain" size="sm" onClick={() => setSheet(null)}>취소</Button>
      </Sheet>

      <Sheet open={sheet === "confirm_slot"} onClose={() => setSheet(null)} title="이 시간으로 확정할까요?">
        <p className="rounded-xl bg-g px-3.5 py-3 text-[15px] font-semibold">{c.slots?.find((s) => s.id === slot)?.at} · {c.slots?.find((s) => s.id === slot)?.mode}</p>
        <p className="text-sub text-ink2">확정하면 예약이 저장되고 학부모에게 알림이 가요. 저장 직전에 다른 예약과 겹치는지 다시 확인해요.</p>
        <Button loading={act.isPending} onClick={() => run({ action: "confirm_slot", slotId: slot }, { title: "상담을 확정했어요", sub: c.slots?.find((s) => s.id === slot)?.at })}>확정하기</Button>
        <Button variant="plain" size="sm" onClick={() => setSheet(null)}>취소</Button>
      </Sheet>

      <Sheet open={sheet === "note"} onClose={() => setSheet(null)} title={c.directorNote ? "담임에게 남긴 지시 고치기" : "담임에게 지시 남기기"}>
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={4} placeholder="예: 규정은 유지하되 개별 기상 시간 조정은 허용해 주세요." className="rounded-xl bg-g px-3.5 py-3 text-[15px] outline-none focus:shadow-[0_0_0_4px_var(--tint)]" />
        <Button loading={act.isPending} lockedReason={text.trim().length < 2 ? "지시 내용을 써 주세요" : text.trim() === c.directorNote ? "고칠 말을 써 주세요" : undefined} onClick={() => run({ action: "note", text }, { title: c.directorNote ? "지시를 고쳤어요" : "지시를 남겼어요", sub: c.assignee ? "담임이 이 글에서 볼 수 있어요" : "담당을 정하면 그 선생님이 볼 수 있어요" })}>남기기</Button>
        <Button variant="plain" size="sm" onClick={() => setSheet(null)}>취소</Button>
      </Sheet>

      <Sheet open={sheet === "reclassify"} onClose={() => setSheet(null)} title="긴급 사유를 골라 주세요">
        <ReasonChips<RiskCategory> options={RISK_REASONS} value={riskCode} onChange={setRiskCode} />
        <Button loading={act.isPending} lockedReason={riskCode ? undefined : "긴급 사유를 골라 주세요"} onClick={() => {
          if (riskCode) run({ action: "reclassify", risk: "urgent", riskCategory: riskCode, reason: `${director ? "원장" : "담임"} 판단 · ${RISK_REASONS[riskCode]}` }, { title: "긴급으로 분류했어요", sub: director ? "지시를 남기면 담임이 이어서 답해요" : "원장님께도 알렸어요" });
        }}>긴급으로 분류</Button>
        <Button variant="plain" size="sm" onClick={() => setSheet(null)}>취소</Button>
      </Sheet>
    </article>
  );
}

function ReviewedConsultation({ loading, failed, pending, count, refresh, ready, children }: {
  loading: boolean; failed: boolean; pending: StaffReview[]; count: number | null | undefined;
  refresh: () => void; ready: boolean; children: ReactNode;
}) {
  if (loading) return <p role="status">검토 상태를 확인하고 있어요</p>;
  const retry = <Button onClick={refresh}>검토 상태 다시 불러오기</Button>;
  if (failed) return retry;
  const review = pending.find((r) => r.kind === "consult_slots" && r.allowed_actions.length);
  if (count == null || (pending.length && !review)) return <p role="status">다른 담당자 확인을 기다리고 있어요</p>;
  if (!review) {
    if (!count) return <p role="status">학부모가 시간을 고르면 확정할 수 있어요</p>;
    return ready ? children : retry;
  }
  return (
    <Link to="/teacher/reviews" state={{ reviewId: review.id }}
      className="flex min-h-11 items-center justify-center rounded-xl bg-tint font-semibold text-accent-ink">
      검토함에서 상담 확인하기<Icon name="chevR" />
    </Link>
  );
}

function ConsultActions({ open, slot }: { open: (k: SheetKind) => void; slot: string }) {
  return (
    <div className="grid grid-cols-[1fr_1fr_2fr] gap-2">
      <Button variant="gray" size="sm" onClick={() => open("reject_time")}>시간 거절</Button>
      <Button variant="gray" size="sm" onClick={() => open("reject")}>상담 거절</Button>
      <Button onClick={() => open("confirm_slot")} lockedReason={slot ? undefined : "확정할 시간을 골라 주세요"}>확정하기</Button>
    </div>
  );
}

function TeacherActions({ c, open, draft, editNow, slot, pending, run, directorReply = false }: { c: Card; open: (k: SheetKind) => void; draft: string; editNow: () => void; slot: string; pending: boolean; run: (b: CardAction, ok: { title: string; sub?: string }) => void; directorReply?: boolean }) {
  if (c.kind === "rule_proposal" && c.rule) return <RuleActions c={c} />;
  if (c.status === "on_hold")
    return (
      <>
        <p className="text-center text-sub text-ink2">보류 중인 요청이에요. 다시 확인하려면 재개해 주세요</p>
        <Button loading={pending} onClick={() => run({ action: "resume" }, { title: "다시 확인 필요로 옮겼어요", sub: "받은함의 확인 필요에서 볼 수 있어요" })}>재개하기</Button>
      </>
    );
  if (c.risk === "judge")
    return (
      <>
        <p className="text-center text-sub text-ink2">일반이나 긴급으로 다시 분류해 주세요</p>
        <div className="grid grid-cols-2 gap-2">
          <Button variant="tinted" loading={pending} onClick={() => run({ action: "reclassify", risk: "normal", reason: directorReply ? "원장 판단" : "담임 판단" }, { title: "일반으로 분류했어요", sub: directorReply ? "이제 담임이 답할 수 있어요" : "확인 필요로 옮겼어요" })}>일반으로</Button>
          <Button variant="navy" loading={pending} onClick={() => open("reclassify")}>긴급으로</Button>
        </div>
      </>
    );
  if (c.status === "sent_or_booked" && (c.parentConfirmedAt || c.type === "complaint"))
    return <Button icon="approve" onClick={() => open("complete")}>처리 완료</Button>;
  if (c.type === "consultation" && c.kind !== "reply_draft") return <ConsultActions open={open} slot={slot} />;
  /* 체크 에이전트가 통과시키지 않은 초안은 고친 글만 나간다(서버 규칙). 막힐 버튼 대신 고쳐 쓰기를 먼저 낸다 */
  const mustEdit = !!c.draft?.trim() && c.check?.passed === false && draft.trim() === c.draft.trim();
  return (
    <>
      {!directorReply && <div className="grid grid-cols-3 gap-2">
        <Button variant="gray" size="sm" onClick={() => open("hold")}>보류</Button>
        <Button variant="gray" size="sm" onClick={() => open("reject")}>거절</Button>
        <Button variant="gray" size="sm" loading={pending} disabled={c.escalated} onClick={() => open("escalate")}>{c.escalated ? "원장 보고됨" : "원장님께 보고"}</Button>
      </div>}
      {directorReply && <Reassign c={c} />}
      {!directorReply && c.directorNote && c.draft && draft === c.draft && <p className="text-center text-footnote text-ink2">AI는 원장님 지시를 보지 못해요. 답에 들어갔는지 확인해 주세요.</p>}
      {mustEdit ? (
        <>
          <p className="text-center text-sub text-ink2">검사를 통과하지 못한 초안이라 그대로는 보낼 수 없어요</p>
          <Button onClick={editNow}>초안 고쳐 쓰기</Button>
        </>
      ) : <Button loading={pending} onClick={() => open("send")} lockedReason={draft.trim().length < 2 ? "보낼 답을 써 주세요" : undefined}>
        {c.groupedCount ? `승인하고 ${c.groupedCount}명에게 보내기` : "승인하고 보내기"}
      </Button>}
    </>
  );
}

function DirectorActions({ c, open }: { c: Card & { afterBooking?: boolean }; open: (k: SheetKind) => void }) {
  const all = useAllCards();
  if (c.requestId === "-") return <Reassign c={c} />; /* 보호자 글이 아닌 카드(반 알림장)는 담당만 바꾼다 */
  const others = all.filter((x) => x.requestId === c.requestId && x.id !== c.id && x.inboxFilter !== "done");
  /* 담임이 보고의 지시를 기다리는 동안 답장 카드에 남긴 말은 담임을 풀어 주지 못한다. 보고로 보낸다 */
  const report = c.kind !== "director_report" && c.status === "escalated" ? others.find((x) => x.kind === "director_report") : undefined;
  const next = c.closed ? others.find((x) => x.kind !== "director_report") : undefined;
  const over = !c.afterBooking && ["sent_or_booked", "completed", "rejected"].includes(c.status);
  const rule = over || c.status === "needs_info" ? "" : c.type === "consultation" ? "상담 시간은 담임이 정해요." : c.type === "complaint" ? "민원 답은 담임이 확인한 뒤에 나가요." : c.kind === "director_report" && c.status !== "escalated" ? "" : "답은 담임이 확인한 뒤에 나가요.";
  const link = "flex min-h-11 items-center justify-center rounded-xl bg-tint px-3 font-semibold text-accent-ink";
  return (
    <>
      <p role="status" className="text-center text-sub text-ink2"><b className="text-ink">{turnLine(c, next)}</b>{rule && <><br />{rule}</>}</p>
      {next ? <Link to={`/director/inbox/${next.id}`} className={link}>담임 글에서 지시 고치기</Link> : !c.closed && !over && (
        <div className="grid grid-cols-2 gap-2">
          <Reassign c={c} />
          {report ? <Link to={`/director/inbox/${report.id}`} className={link}>원장 보고에서 지시하기</Link>
            : <Button onClick={() => open("note")}>{c.directorNote ? "지시 고치기" : "지시 남기기"}</Button>}
        </div>
      )}
    </>
  );
}

/** 개인 규칙 제안 카드의 켜기·거절 (API 20) */
function RuleActions({ c }: { c: Card }) {
  const decide = useRuleDecision();
  const toast = useToast();
  const go = (decision: "activate" | "decline") =>
    decide.mutate(
      { ruleId: c.rule!.id, decision },
      {
        onSuccess: () => toast({ kind: "ok", title: decision === "activate" ? "규칙을 켰어요" : "제안을 거절했어요", sub: decision === "activate" ? "에이전트가 참고할 수 있어요" : "같은 이유로 세 번 더 거절하면 다시 제안해요" }),
        onError: (e) => toast({ kind: "error", title: e instanceof ApiError && e.status === 409 ? "이미 처리한 제안이에요" : "처리하지 못했어요", sub: e instanceof ApiError && e.status === 409 ? undefined : "연결을 확인하고 다시 눌러 주세요" }),
      },
    );
  return (
    <div className="grid grid-cols-[1fr_2fr] gap-2">
      <Button variant="gray" loading={decide.isPending} onClick={() => go("decline")}>제안 거절</Button>
      <Button loading={decide.isPending} onClick={() => go("activate")}>규칙 켜기</Button>
    </div>
  );
}
