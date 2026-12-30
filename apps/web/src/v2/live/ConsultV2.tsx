import { term } from "@/domain/wording";
/* 선생님 v2 상담 (12/22 성주 "학부모랑 비슷하게 바로 만들어" → "흐름 맞춰줘").
   캔버스 '상담·화상상담'(483ZvnvsAgRSB9Qyx3tamn) 흐름 그대로:
   상담 목록(오늘 상담 큰 카드 → 할 일 → 예정 → 지난 상담) → 들어가기 전 → 화상 중(Video-T) → 끝난 뒤 녹음 올리기(After-T) → 기록 확인·확정.
   API는 팀 서버 그대로(예약 담임 본인만). 12/23 화상 중 [녹음 시작·멈춤]은 POST recording-status로 보호자 화면에도 알린다.
   12/24 화상 중 녹음은 화상 방 안 녹음기가 실제로 녹음하고(callRecording.ts), 나가면 파일 고르기 없이 올라간다.
   12/22 성주 결정: 녹음 안 한 상담은 할 일 아님(끝난 일), 녹음 안내는 상담 화면 처음에, 늦어짐은 다음 보호자에게 알림·화상 안에선 둘 다 같은 띠,
   밀린 상담은 선생님이 다시 잡기, 취소는 이유 필수, '맞는 시간 없음'이면 원하는 때 한 줄. */
import { AGENT } from "@/domain/agentNames";
import { useCallback, useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useParams } from "react-router";
import { useQueries } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { useConsultDelay, type Cancellation, type Slot } from "@/api/requests";
import { useNotifications } from "@/api/notifications";
import { recordingFailure, useConsult, useConsultCancel, useConsultJoin, useConsultMode, useConsultNote, useConsults, useEditNote, useRecordingStatus, useUploadRecording, askMedia, jitsiRoomUrl, type Booking, type ConsultNote, type Join, type NoteAction, type NoteContent, type SensitiveMention } from "@/api/consult";
import { SymbolMark } from "@/components/Brand";
import { Back, Chev } from "./Icons";
import { Fail, LoadFail, LoadFailLine, OnLine, OnSay, OnState } from "./OnState";
import { ListRow } from "./ListRow";
import { Preparation } from "./Preparation";
import { dayWord, hm, isTodayKST, ymd } from "./when";
import { useSheetBack } from "@/components/useSheetBack";
import { markDraftSaved } from "@/lib/draftGuard";
import { clearRecording, savedRecording, useCallRecorder, type RecFail } from "./callRecording";

const MIN = 60_000, DAY = 86_400_000;
/* AI 이름(12/22): 상담 기록 초안은 서버 상담 분석(agents/consultations.py)이 만들고 팀 이름표에 따로 이름이 없어 'AI'.
   스케줄 에이전트는 실제로 시간 후보를 고르는 곳(받은함 consult_slots, '맞는 시간 없음' 뒤 새 후보)에만 쓴다 */
const NOTE_AGENT = "AI";
const SCHEDULE_AGENT = AGENT.schedule;
const day = dayWord;
const MODE = { in_person: "대면", video: "화상" } as const;
const modeOf = (b: Booking) => (b.mode === "video" ? "video" : "in_person");
const when = (b: Booking) => `${day(b.period.start)} ${hm(b.period.start)} ~ ${hm(b.expected_end_at ?? b.period.end)}`;
/* 늦어짐을 알린 상담은 바뀐 끝 시각까지가 상담 시간이다(서버 closes_at과 같은 기준) */
const span = (b: Booking) => ({ s: new Date(b.period.start).getTime(), e: new Date(b.expected_end_at ?? b.period.end).getTime() });
/** 앞 상담이 늦어져 이 상담이 밀리면 서버가 예상 시작 시각을 준다(expected_start_at). 화면에서 따로 셈하지 않는다 */
const pushedTo = (b: Booking, now: number) => (b.expected_start_at && new Date(b.expected_start_at).getTime() > now ? b.expected_start_at : null);
/** 보호자가 '맞는 시간 없음'을 고르며 남긴 원하는 때. 서버가 담임에게 parent_message 알림 본문으로 보낸다(notifications.py) */
function usePreferred() {
  const n = useNotifications();
  return (requestId: string) => (n.data?.items ?? []).filter((x) => x.kind === "parent_message" && x.request_id === requestId && x.body).sort((a, b) => b.deliver_after.localeCompare(a.deliver_after))[0]?.body ?? null;
}

function useNow(step = 30_000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const h = setInterval(() => setNow(Date.now()), step); return () => clearInterval(h); }, [step]);
  return now;
}

function Head({ title, sub, back = "전체", to = "/teacher/all" }: { title: string; sub?: string; back?: string; to?: string }) {
  return (
    <header className="hd">
      <div className="f1"><Link to={to} className="back"><Back />{back}</Link><h1>{title}</h1>{sub && <p className="sub num">{sub}</p>}</div>
    </header>
  );
}

const Ico = {
  cal: <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M3 10h18M8 3v4M16 3v4" /></svg>,
  mic: <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></svg>,
  doc: <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6M9 13h6M9 17h4" /></svg>,
  room: <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M4 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16M2 21h20M12 12h.01" /></svg>,
  video: <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" /><path d="m16 10 5-3v10l-5-3" /></svg>,
  check: <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5" /></svg>,
  up: <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M12 16V4M7 9l5-5 5 5M4 20h16" /></svg>,
};

/** 아직 예약이 없는 신청이 어디까지 왔는지. 보호자가 고른 시간이 있을 때만 선생님이 확정할 수 있다 */
function planOf(status: string, slots: Slot[]) {
  if (status === "awaiting_review" && slots.some((x) => x.status === "chosen_by_parent"))
    return { mine: true, tag: "시간 확정", title: "상담 시간을 확정해 주세요", sub: "받은함에서 보호자가 고른 시간 중 하나를 확정해 주세요." };
  if (status === "needs_info") return slots.some((x) => x.status === "proposed")
    ? { mine: false, tag: "보호자가 고르는 중", title: "보호자가 시간을 고르고 있어요", sub: "보호자가 고르면 받은함에서 확정할 수 있어요." }
    : { mine: false, tag: "보호자 답 기다림", title: "보호자 답을 기다리고 있어요", sub: "보호자가 답하면 시간 후보를 다시 골라요." };
  if (status === "escalated") return { mine: false, tag: "원장님 확인 중", title: "원장님이 확인하고 있어요", sub: "진행 상황은 받은함에서 볼 수 있어요." };
  if (status === "on_hold") return { mine: false, tag: "보류", title: "보류해 둔 상담이에요", sub: "다시 볼 날은 받은함에서 볼 수 있어요." };
  if (status === "classified") return { mine: false, tag: "미배정", title: "담당 선생님을 정하고 있어요", sub: "담당이 정해지면 시간 후보를 골라요." };
  if (status === "awaiting_review") return { mine: true, tag: "확인 필요", title: "받은함에서 확인해 주세요", sub: "아직 보호자가 고른 시간이 없어요. 글을 보고 이어서 처리해 주세요." };
  return { mine: false, tag: "후보 고르는 중", title: "시간 후보를 고르고 있어요", sub: "후보가 나오면 보호자가 시간을 골라요." };
}

type Item = ReturnType<typeof useConsults>["items"][number];

/* ── 상담 목록 ── */
export function ConsultsV2() {
  const [pages, setPages] = useState(1);
  const q = useConsults(pages);
  const now = useNow();
  const [showPast, setShowPast] = useState(false);
  const live = q.items.filter((i) => !["rejected", "cancelled"].includes(i.req.status));
  const booked = live.filter((i) => i.booking);
  const open = booked.filter((i) => span(i.booking!).e + 30 * MIN > now).sort((a, b) => span(a.booking!).s - span(b.booking!).s);
  const past = booked.filter((i) => span(i.booking!).e + 30 * MIN <= now).sort((a, b) => span(b.booking!).s - span(a.booking!).s);
  /* 12/24 QA: 끝난 상담이 30분 동안 맨 위 카드와 '예정'에 남아 다음 상담을 가렸다. 아직 안 끝난 것 가운데 가장 가까운 상담을 위에 두고, 끝난 것은 '방금 끝난 상담'으로 나눈다 */
  const ended = (i: Item) => span(i.booking!).e <= now;
  const hero = open.find((i) => !ended(i) && isTodayKST(i.booking!.period.start, now));
  const justEnded = open.filter(ended);
  const upcoming = open.filter((i) => i !== hero && !ended(i));
  const planning = live.filter((i) => !i.booking && !i.loading && !i.failed && i.req.status !== "completed");
  /* 지난 2주 상담은 기록 상태를 보고 할 일로 올린다 */
  const recent = past.filter((i) => span(i.booking!).e > now - 14 * DAY);
  const visibleNotes = showPast ? past : recent;
  const notes = useQueries({
    queries: visibleNotes.map((i) => ({
      queryKey: ["consult-note", i.booking!.id],
      queryFn: () => api<ConsultNote>(`/api/v1/consultations/${i.booking!.id}/note`).catch((e) => { if (e instanceof ApiError && e.status === 404) return null; throw e; }),
    })),
  });
  const noteOf = (id: string) => notes[visibleNotes.findIndex((i) => i.booking!.id === id)]?.data;
  const todoRec = recent.flatMap((i) => {
    const n = noteOf(i.booking!.id);
    if (!n || n.status === "confirmed") return []; /* 녹음 안 한 상담은 끝난 일(12/22) */
    /* 무엇을 하면 되는지는 들어간 화면이 알려 준다. 목록은 누구·때·제목과 짧은 상태만(12/28 성주) */
    const tag = n.status === "draft" ? "기록 확인" : n.status === "failed" ? (n.ai_original?.transcript ? "기록 쓰기" : "다시 올리기") : "정리 중";
    return [{ i, tag, ai: n.status === "pending" || n.status === "processing" }];
  });
  const drafts = todoRec.filter((x) => noteOf(x.i.booking!.id)?.status === "draft");
  const working = todoRec.filter((x) => x.ai);
  const who = (n: string | null) => (n ? `${n} · ` : "");
  const pushed = open.filter((i) => pushedTo(i.booking!, now));
  const todoN = planning.filter((i) => planOf(i.req.status, i.slots).mine).length + todoRec.filter((x) => !x.ai).length + pushed.length;

  return (
    <>
      <Head title="상담" sub="우리 반" />
      <main className="main">
        {q.isLoading && <div className="card" style={{ height: 160 }} />}
        {q.isError && <LoadFail title="상담을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {live.some((i) => i.failed) && <LoadFailLine text="상담 일부를 불러오지 못했어요" onRetry={() => void q.retryDetails()} />}
        {q.isSuccess && live.length === 0 && <OnState title="예정된 상담이 없어요" sub="보호자가 상담을 신청하면 받은함에 먼저 와요." />}

        {drafts.length > 0
          ? <OnLine motion="curious" to={`/teacher/consults/${drafts[0].i.req.id}`}>{NOTE_AGENT}가 상담 기록 초안 {drafts.length}개를 만들었어요. <b>확인하고 확정해 주세요</b></OnLine>
          : working.length > 0 && <OnLine motion="scan">{NOTE_AGENT}가 상담 녹음 {working.length}개를 기록으로 정리하고 있어요</OnLine>}

        {hero && <Hero i={hero} now={now} />}

        {(planning.length > 0 || todoRec.length > 0 || pushed.length > 0) && (
          <section>
            <p className="gt">할 일{todoN > 0 && <span className="num" style={{ color: "var(--blue-ink)", marginLeft: 6 }}>{todoN}</span>}</p>
            <div className="card rlist">
              {pushed.map((i) => <ListRow key={`p${i.req.id}`} to={`/teacher/consults/${i.req.id}`} name={i.req.child_name} childId={i.req.child_id} meta={`${who(i.req.child_name)}${day(i.booking!.period.start)} ${hm(i.booking!.period.start)}`} title={i.req.title} state="다시 잡기" mine />)}
              {planning.map((i) => { const plan = planOf(i.req.status, i.slots);
                return <ListRow key={i.req.id} to={`/teacher/consults/${i.req.id}`} name={i.req.child_name} childId={i.req.child_id} meta={`${i.req.child_name ? `${i.req.child_name} 보호자 · ` : ""}상담 신청`} title={i.req.title} state={plan.tag} mine={plan.mine} />; })}
              {todoRec.map(({ i, tag, ai }) => <ListRow key={i.req.id} to={`/teacher/consults/${i.req.id}`} name={i.req.child_name} childId={i.req.child_id} meta={`${who(i.req.child_name)}${day(i.booking!.period.start)}`} title={i.req.title} state={tag} mine={!ai} />)}
            </div>
          </section>
        )}

        {justEnded.length > 0 && (
          <section>
            <p className="gt">방금 끝난 상담</p>
            <div className="card rlist">
              {justEnded.map((i) => { const b = i.booking!; return <ListRow key={i.req.id} to={`/teacher/consults/${i.req.id}`} name={i.req.child_name} childId={i.req.child_id} meta={`${who(i.req.child_name)}${hm(b.expected_end_at ?? b.period.end)}에 끝남 · ${MODE[modeOf(b)]}`} title={i.req.title} />; })}
            </div>
          </section>
        )}

        {upcoming.length > 0 && (
          <section>
            <p className="gt">예정</p>
            <div className="card rlist">
              {upcoming.map((i) => { const b = i.booking!; return <ListRow key={i.req.id} to={`/teacher/consults/${i.req.id}`} name={i.req.child_name} childId={i.req.child_id} state="확정" meta={`${who(i.req.child_name)}${day(b.period.start)} ${hm(b.period.start)} · ${MODE[modeOf(b)]}`} title={i.req.title} />; })}
            </div>
          </section>
        )}

        {past.length > 0 && (
          <>
            <button type="button" className="card cs-press" aria-expanded={showPast} onClick={() => setShowPast((v) => !v)}
              style={{ flexDirection: "row", justifyContent: "space-between", alignItems: "center", height: 52, padding: "0 16px", fontSize: 15, fontWeight: 600, color: "var(--ink2)" }}>
              지난 상담 {past.length}건<span style={{ display: "inline-flex", transform: showPast ? "rotate(90deg)" : undefined, transition: "transform var(--t2) var(--ease)" }}><Chev /></span>
            </button>
            <div className={`cs-fold${showPast ? " open" : ""}`} aria-hidden={!showPast} inert={!showPast}><div><div className="card rlist">
              {past.map((i) => { const b = i.booking!; return <ListRow key={i.req.id} to={`/teacher/consults/${i.req.id}`} name={i.req.child_name} childId={i.req.child_id} meta={`${who(i.req.child_name)}${day(b.period.start)} · ${MODE[modeOf(b)]}`} state={noteOf(b.id)?.status === "confirmed" ? "기록 확정함" : noteOf(b.id) === null ? "녹음 없음" : undefined} title={i.req.title} />; })}
            </div></div></div>
          </>
        )}
        {q.items.length < q.total && <button type="button" className="btn gray" style={{ height: 48 }} disabled={q.isFetching} onClick={() => setPages((n) => n + 1)}>{q.isFetching ? "더 불러오는 중" : `${Math.min(50, q.total - q.items.length)}건 더 보기`}</button>}
      </main>
    </>
  );
}

/** 오늘 상담 큰 카드(캔버스 List 맨 위 파란 카드) */
function Hero({ i, now }: { i: Item; now: number }) {
  const b = i.booking!, { s, e } = span(b), video = modeOf(b) === "video";
  const during = now >= s && now <= e;
  const line = during ? "지금 상담 시간이에요" : video ? (now >= s - 10 * MIN ? "지금 들어갈 수 있어요" : `${hm(new Date(s - 10 * MIN).toISOString())}부터 들어갈 수 있어요`) : b.room ? `${b.room}에서 만나요` : "대면 상담이에요";
  const cta = video ? (now >= s - 10 * MIN ? "화상 상담 열기" : "들어가기 전에 확인하기") : "상담 보기";
  return (
    <Link to={`/teacher/consults/${i.req.id}`} className="cs-press" style={{ display: "flex", flexDirection: "column", gap: 6, padding: 16, borderRadius: 16, background: "var(--blue-fill)", color: "#fff", boxShadow: "0 8px 20px rgba(47,91,234,.26)" }}>
      <span style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <span className="num" style={{ fontSize: 13.5, fontWeight: 700, opacity: 0.92 }}>오늘 {hm(b.period.start)} ~ {hm(b.expected_end_at ?? b.period.end)}</span>
        <span style={{ display: "inline-flex", alignItems: "center", gap: 4, height: 24, padding: "0 9px", borderRadius: 999, background: "rgba(11,31,58,.24)", fontSize: 12.5, fontWeight: 700 }}>{video && Ico.video}{MODE[modeOf(b)]}</span>
      </span>
      <span className="dp" style={{ fontWeight: 700, fontSize: 19, lineHeight: "26px" }}>{i.req.title || "상담"}</span>
      <span style={{ fontSize: 13.5, opacity: 0.92, display: "flex", alignItems: "center", gap: 8 }}>{during && <span className="cs-live" aria-hidden="true" />}{i.req.child_name ? `${i.req.child_name} 보호자 · ` : ""}{line}</span>
      <span style={{ marginTop: 6, height: 44, borderRadius: 12, background: "#fff", color: "#2449C9", fontWeight: 700, fontSize: 15, display: "grid", placeItems: "center" }}>{cta}</span>
    </Link>
  );
}

/* ── 상담 하나 ── */
export function ConsultV2() {
  const { requestId = "" } = useParams();
  const q = useConsult(requestId);
  const now = useNow();
  const [room, setRoom] = useState<Join | null>(null);
  const [left, setLeft] = useState(false);
  const [cancel, setCancel] = useState<"cancel" | "reschedule" | null>(null);
  const [preset, setPreset] = useState(false); /* 앞 상담이 길어져서 다시 잡을 때만 이유를 미리 채운다 */
  const preferred = usePreferred();
  const from = (useLocation().state as { back?: { to: string; label: string } } | null)?.back; /* 채팅에서 연 글의 시간을 확정하고 왔으면 채팅으로 */
  const back = from ? { back: from.label, to: from.to } : { back: "상담", to: "/teacher/consults" };
  const d = q.data;
  const child = d?.request.child_name ?? null;
  const b = (d?.consultation?.booking ?? null) as Booking | null;
  const title = d?.request.title || "상담";

  if (q.isLoading) return <><Head title="상담" {...back} /><main className="main"><div className="card" style={{ height: 180 }} /></main></>;
  if (q.isError || !d) return (
    <><Head title="상담" {...back} />
      <main className="main"><LoadFail title="상담을 불러오지 못했어요" onRetry={() => void q.refetch()} /></main></>
  );
  const sub = (x: string) => (child ? `${child} · ${x}` : x);
  if (["rejected", "cancelled"].includes(d.request.status)) {
    const cancels = d.consultation?.cancellations;
    const last = cancels?.at(-1)?.rescheduled === false ? cancels.at(-1) : undefined;
    return (
      <><Head title={title} sub={sub(last ? "취소함" : "진행하지 않음")} {...back} />
        <main className="main"><OnState title={last ? `${last.cancelled_by === "parent" ? "보호자가" : "선생님이"} 취소한 상담이에요` : "진행하지 않는 상담이에요"} sub={last ? `이유: ${last.reason}` : "대화는 받은함에서 볼 수 있어요."}><Link to="/teacher/inbox" className="btn">받은함 열기</Link></OnState>
          <Cancels items={cancels} />
        </main></>
    );
  }
  if (!b) {
    const waiting = d.request.status === "needs_info";
    const pref = waiting ? preferred(requestId) : null, slots = d.consultation?.slots ?? [], plan = planOf(d.request.status, slots);
    const question = waiting ? d.consultation?.question : null;
    const firstMessage = d.messages?.find((message) => message.sender_role === "parent")?.body;
    return (
      <><Head title={title} sub={sub(term(d.request.status_label))} {...back} />
        <main className="main">
          {pref && slots.some((x) => x.status === "proposed") && <OnLine motion="scan">보호자가 원하는 때를 보고 {SCHEDULE_AGENT}가 새 시간 후보를 다시 골랐어요</OnLine>}
          <OnState mood={waiting ? "working" : "empty"} title={plan.title} sub={question ?? (pref ? `원하는 때: ${pref}. ${plan.sub}` : plan.sub)}>
            <Link to="/teacher/inbox" className="btn">받은함 열기</Link>
          </OnState>
          {question && <section className="card" aria-label="보호자가 알린 희망">
            {firstMessage && <p className="fn">처음 보낸 글: {firstMessage}</p>}
            {(d.consultation?.wishes ?? []).map((wish, i) => <p className="fn" key={i}>{day(wish.at)} {hm(wish.at)}에 알린 때: {wish.text}</p>)}
          </section>}
          <Cancels items={d.consultation?.cancellations} />
        </main></>
    );
  }
  if (room) return <Call room={room} b={b} requestId={requestId} child={child} onLeave={() => { setRoom(null); setLeft(true); }} />;

  const { s, e } = span(b);
  /* 밀린 상담은 예상 시작 시각까지 아직 시작 전이다. 서버도 그때까지 취소와 다시 잡기를 받는다(consultations/cancellation) */
  const until = pushedTo(b, now);
  const phase = now < s ? "before" : now <= e || until ? "during" : "after";
  const video = modeOf(b) === "video";
  return (
    <>
      <Head title={title} sub={sub(`${when(b)} · ${MODE[modeOf(b)]}`)} {...back} />
      <main className="main">
        {left && <OnLine motion="curious">{phase === "after" ? `상담을 마쳤어요. 녹음했다면 올려 주세요. ${NOTE_AGENT}가 기록 초안을 만들어요` : "상담에서 나왔어요. 끝나고 30분까지 다시 들어갈 수 있어요"}</OnLine>}
        {until && !cancel && (
          <section className="card" style={{ gap: 8 }}>
            <p className="hl">앞 상담이 {hm(until)}까지 이어져 이 상담과 겹쳐요</p>
            <p className="fn">보호자에게 대체 시간 안내가 갔어요. 시간을 다시 잡아 주세요.</p>
            <button type="button" className="btn pri" onClick={() => { setPreset(true); setCancel("reschedule"); }}>시간 다시 잡기</button>
          </section>
        )}
        {cancel && <CancelCard b={b} requestId={requestId} mode={cancel} overran={preset} onClose={() => setCancel(null)} />}
        {phase === "after" ? (
          <>
            <RecordFlow bookingId={b.id} />
            {video && now <= e + 30 * MIN && <Enter b={b} now={now} onJoin={setRoom} again />}
          </>
        ) : (
          <>
            {video && phase === "during" && <RecordFlow bookingId={b.id} quiet={!left} />}
            {video ? <Enter b={b} now={now} onJoin={setRoom} /> : (
              <section className="card" style={{ gap: 6 }}>
                <p className="hl">{until ? `${hm(until)}쯤 만나요` : phase === "during" ? "지금 상담 시간이에요" : `${day(b.period.start)} ${hm(b.period.start)}에 만나요`}</p>
                <p className="fn">{b.room ? `${b.room}에서 대면으로 상담해요.` : "대면으로 상담해요."}</p>
                {/* 12/23 성주 A안(장부 화면-32): 대면은 녹음 버튼이 없어 문구로만 알린다. 보호자 화면은 "녹음할 수도 있어요" */}
                <p className="fn">녹음하려면 시작할 때 보호자께 먼저 말씀해 주세요. 녹음 파일은 끝난 뒤 여기에서 올려요.</p>
              </section>
            )}
            <Preparation sourceId={b.id} card />
            {phase === "during" && !until && !video && <DelayCard b={b} requestId={requestId} />}
            {/* 서버는 상담 시작 전까지만 방식을 바꿀 수 있다(consultation_video.check) */}
            {phase === "before" && <ModeSwitch b={b} requestId={requestId} />}
            {/* 12/24 QA: 선생님도 취소 말고 '시간 다시 잡기'를 고를 수 있다. 예약을 풀고 보호자에게 새 후보가 간다 */}
            {(phase === "before" || until) && !cancel && (
              <div className="row" style={{ justifyContent: "center", gap: 18 }}>
                {(until ? (["cancel"] as const) : (["reschedule", "cancel"] as const)).map((k) => (
                  <button key={k} type="button" className="txtbtn" onClick={() => { setPreset(false); setCancel(k); }} style={{ color: "var(--ink2)", fontSize: 14, fontWeight: 600, textDecoration: "underline", minHeight: 44 }}>{k === "cancel" ? "상담 취소" : "시간 다시 잡기"}</button>
                ))}
              </div>
            )}
          </>
        )}
        <Cancels items={d.consultation?.cancellations} />
        <p className="fn" style={{ textAlign: "center" }}>상담 기록은 담임 선생님만 볼 수 있어요</p>
      </main>
    </>
  );
}

/* 취소하거나 다시 잡은 기록. 서버가 모두 주는데 마지막 이유만 보여서, 누가 언제 왜 바꿨는지 한곳에 모은다 */
function Cancels({ items }: { items?: Cancellation[] }) {
  if (!items?.length) return null;
  return (
    <section className="card" style={{ gap: 10 }} aria-label="취소·변경 기록">
      <p className="hl">취소·변경 기록</p>
      {items.map((c) => (
        <div key={c.id}>
          <p className="fn" style={{ color: "var(--ink)" }}>{c.cancelled_by === "parent" ? "보호자가" : "선생님이"} {c.rescheduled ? "시간을 바꾸기로 했어요" : "취소했어요"} · {day(c.cancelled_at)} {hm(c.cancelled_at)}</p>
          <p className="fn" style={{ overflowWrap: "anywhere" }}>원래 시간 {day(c.period.start)} {hm(c.period.start)}{c.reason ? ` · “${c.reason}”` : ""}</p>
        </div>
      ))}
    </section>
  );
}

/* 상담 취소·다시 잡기(12/22 성주): 이유는 꼭 쓰고 보호자에게 함께 전해진다(민원 방지). 다시 잡기는 예약을 풀고 시간 고르기로 되돌린다.
   서버 API는 [제안] 상태 → useConsultCancel 참고 */
function CancelCard({ b, requestId, mode, overran, onClose }: { b: Booking; requestId: string; mode: "cancel" | "reschedule"; overran?: boolean; onClose: () => void }) {
  const m = useConsultCancel(requestId);
  const re = mode === "reschedule";
  const [reason, setReason] = useState(re && overran ? "앞 상담이 길어져서 시간을 다시 잡으려고 해요." : "");
  const ok = reason.trim().length >= 5;
  const err = m.error instanceof ApiError ? m.error : null;
  return (
    <section className="card cs-in" style={{ gap: 10 }}>
      <div><p className="hl">{re ? "시간을 다시 잡을까요?" : "상담을 취소할까요?"}</p>
        <p className="fn">{re ? "지금 예약을 풀고 보호자가 새 시간을 고르게 해요." : "취소하면 보호자에게 알림이 가요."} 이유는 보호자에게 그대로 전해져요.</p></div>
      <F label="이유 (꼭 써 주세요)"><textarea className="field" rows={3} maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="예: 아이 일정과 겹쳐서 다른 날로 바꾸려고 해요."
        style={{ width: "100%", borderRadius: 12, padding: "10px 12px", fontSize: 15, lineHeight: 1.5, background: "transparent", resize: "vertical" }} /></F>
      <div className="row" style={{ gap: 8 }}>
        <button type="button" className="btn f1" onClick={onClose}>그대로 두기</button>
        <button type="button" className="btn pri" style={{ flex: 2 }} disabled={!ok || m.isPending} onClick={() => m.mutate({ bookingId: b.id, reason: reason.trim(), reschedule: re })}>
          {m.isPending ? "보내는 중" : re ? "다시 잡기" : "취소하기"}</button>
      </div>
      {!ok && reason.length > 0 && <p className="fn">이유를 5자 이상 써 주세요.</p>}
      {m.isError && <Fail>{err?.status === 404 || err?.status === 405 ? "이 상담을 찾지 못했어요. 상담 목록을 다시 열어 주세요." : err?.status === 409 ? why(err, "상담 상태가 바뀌었어요. 최신 내용을 확인해 주세요.") : "보내지 못했어요. 다시 눌러 주세요."}</Fail>}
    </section>
  );
}

/* 대면 ↔ 화상. 바꾸면 서버가 보호자에게 알림을 보낸다(consultation_booked) */
function ModeSwitch({ b, requestId }: { b: Booking; requestId: string }) {
  const m = useConsultMode(requestId);
  const cur = modeOf(b);
  const [ask, setAsk] = useState<"in_person" | "video" | null>(null);
  const err = m.error instanceof ApiError ? m.error : null;
  return (
    <section className="card" style={{ gap: 10 }}>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
        <div><p className="hl">상담 방식</p>{cur === "in_person" && b.room && <p className="fn">{b.room}</p>}</div>
        <div className="seg" role="radiogroup" aria-label="상담 방식" style={{ width: 150 }}>
          {(["in_person", "video"] as const).map((k) => (
            <button key={k} type="button" role="radio" aria-checked={cur === k} className={cur === k ? "on" : ""} onClick={() => k !== cur && setAsk(k)}>{MODE[k]}</button>
          ))}
        </div>
      </div>
      {ask && (
        <div className="cs-in" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <p className="fn">{MODE[ask]}으로 바꿀까요? 바꾸면 보호자에게 알림이 가요.</p>
          <div className="row" style={{ gap: 8 }}>
            <button type="button" className="btn f1" onClick={() => setAsk(null)}>그대로 두기</button>
            <button type="button" className="btn pri f1" disabled={m.isPending} onClick={() => m.mutate({ bookingId: b.id, mode: ask }, { onSuccess: () => setAsk(null) })}>{m.isPending ? "바꾸는 중" : `${MODE[ask]}으로 바꾸기`}</button>
          </div>
        </div>
      )}
      {err && <Fail>{err.code === "SLOT_TAKEN" ? "그 시간에 상담실이 이미 잡혀 있어요. 대면으로 하려면 시간을 다시 잡아 주세요." : err.status === 409 ? "지금은 방식을 바꿀 수 없어요. 상담 시간이 지났을 수 있어요." : err.status === 422 ? why(err, "바꾸지 못했어요. 다시 눌러 주세요.") : err.status === 403 ? "예약한 담임 선생님만 바꿀 수 있어요." : "바꾸지 못했어요. 다시 눌러 주세요."}</Fail>}
    </section>
  );
}

/* 들어가기 전(화상): 시작 10분 전부터 끝난 뒤 30분까지 열린다 */
function Enter({ b, now, onJoin, again }: { b: Booking; now: number; onJoin: (j: Join) => void; again?: boolean }) {
  const join = useConsultJoin(), qc = useQueryClient();
  const { s } = span(b);
  const opens = s - 10 * MIN;
  const err = join.error instanceof ApiError ? join.error : null;
  const [denied, setDenied] = useState(false);
  /* 허용 창을 먼저 띄우고 허용한 뒤에만 방을 연다(보호자 화면과 같음) */
  const enter = async () => { setDenied(false); if (!(await askMedia())) { setDenied(true); return; } join.mutate(b.id, { onSuccess: onJoin }); };
  const left = Math.ceil((s - now) / MIN);
  /* 오늘이 아니면 날짜를 앞에 붙인다. 시각만 적으면 오늘 그때 열리는 줄 안다 */
  const openAt = new Date(opens).toISOString(), openDay = isTodayKST(openAt, now) ? "" : `${day(openAt)} `;
  if (err?.status === 403) return <OnState mood="error" title="이 상담에는 들어갈 수 없어요" sub="예약한 담임 선생님만 들어갈 수 있어요." />;
  if (err?.status === 409) return <OnState mood="error" title="지금은 들어갈 수 없어요" sub="시간이 지났거나 대면으로 바뀌었을 수 있어요.">
    <button type="button" className="btn" onClick={() => { join.reset(); void qc.invalidateQueries({ queryKey: ["request"] }); }}>상담 다시 확인하기</button></OnState>;
  return (
    <section className="card" style={{ gap: 10 }}>
      <div className="row" style={{ gap: 10, alignItems: "center" }}>
        <SymbolMark motion={now < opens ? "blink" : "curious"} className="size-[36px]" />
        <div className="f1">
          <p className="hl">{again ? "끝나고 30분까지 다시 들어갈 수 있어요" : now < opens ? `${openDay}${hm(openAt)}부터 들어갈 수 있어요` : left > 0 ? `${left}분 뒤 시작해요` : "지금 상담 시간이에요"}</p>
          {!again && now < opens && <p className="fn num">{left >= 1440 ? `${Math.floor(left / 1440)}일 남았어요` : left > 60 ? `${Math.floor(left / 60)}시간 ${left % 60}분 남았어요` : `${left}분 남았어요`}</p>}
        </div>
      </div>
      {!again && (
        <div className="list">
          <p className="li" style={{ minHeight: 44, gap: 10 }}><b style={{ width: 86, flex: "none", fontSize: 14 }}>카메라·마이크</b><span className="fn">들어가면 사용을 물어봐요. 허용해 주세요.</span></p>
          <p className="li" style={{ minHeight: 44, gap: 10 }}><b style={{ width: 86, flex: "none", fontSize: 14 }}>녹음</b><span className="fn">화상 안에서 [녹음 시작]을 눌러 주세요. 켜 둔 동안 보호자 화면에도 '녹음 중'이 떠요. 나가면 녹음 파일이 올라가요.</span></p>
        </div>
      )}
      <button type="button" className={`b1${now < opens ? " off" : ""}`} disabled={now < opens || join.isPending} onClick={enter}>
        {now < opens ? `${openDay}${hm(openAt)}에 열려요` : join.isPending ? "들어가는 중" : again ? "다시 들어가기" : "화상 들어가기"}
      </button>
      {denied && <Fail>마이크를 쓸 수 없어요. 마이크가 연결돼 있는지, 카메라·마이크 사용이 허용돼 있는지(브라우저는 주소창 왼쪽, 앱은 휴대폰 설정) 확인하고 다시 눌러 주세요.</Fail>}
      {join.isError && <Fail>들어가지 못했어요. 다시 눌러 주세요.</Fail>}
    </section>
  );
}

/** 늦어짐 시각 선택지(12/22 성주 승인): 5분 단위로 맞추고 지난 시각은 뺀다.
 *  첫 칸 = max(끝나는 시각+10분, 지금+5분)을 5분 단위로 올림, 이어서 +5분·+20분(4:30 종료면 4:40·4:45·5:00, 캔버스 Video-T).
 *  서버 조건(consultation_alerts.valid_delay)에 맞춰 원래 종료+3시간 안·같은 날만 남긴다. */
function delayOptions(b: Booking, now: number): string[] {
  const FIVE = 5 * MIN, up = (x: number) => Math.ceil(x / FIVE) * FIVE;
  const sched = new Date(b.period.end).getTime();
  const end = new Date(b.expected_end_at ?? b.period.end).getTime();
  const first = Math.max(up(end + 10 * MIN), up(now + 5 * MIN));
  return [0, 5, 20].map((n) => first + n * MIN)
    .filter((x) => x <= sched + 180 * MIN && ymd(new Date(x).toISOString()) === ymd(b.period.start))
    .map((x) => new Date(x).toISOString());
}

/* 늦어짐: 끝날 시각을 골라 알린다(캔버스 Video-T 시트). 알림은 겹치는 다음 상담 보호자에게만 간다(consultation_alerts).
   지금 보호자는 화상 안 띠로 같이 본다(학부모 캔버스: '○시 ○분까지 이어서 상담해요') */
function DelayPick({ b, requestId, onClose, onDone }: { b: Booking; requestId: string; onClose: () => void; onDone?: (iso: string | null) => void }) {
  const m = useConsultDelay(requestId), qc = useQueryClient();
  const opts = delayOptions(b, Date.now());
  const [pick, setPick] = useState(opts[1] ?? opts[0]);
  if (!opts.length) return (
    <>
      <p className="hl">더 늦출 수 없어요</p>
      <p className="fn">원래 끝나는 시각에서 3시간 안, 같은 날까지만 알릴 수 있어요.</p>
      <button type="button" className="btn" onClick={onClose}>닫기</button>
    </>
  );
  if (m.data && !onDone) return (
    <>
      <p className="hl" role="status">{m.data.booking.expected_end_at ? `${hm(m.data.booking.expected_end_at)}까지로 알렸어요` : "늦어짐을 알렸어요"}</p>
      <p className="fn">{m.data.affected_bookings > 0 ? `겹치는 다음 상담 ${m.data.affected_bookings}건의 보호자에게 알림이 갔어요. 그 상담은 시간을 다시 잡아 주세요.` : "겹치는 다음 상담은 없어요."}</p>
      <button type="button" className="btn" onClick={onClose}>닫기</button>
    </>
  );
  return (
    <>
      <div><p className="hl">몇 시쯤 끝날까요?</p><p className="fn">다음 상담 보호자에게 알림이 가요. 지금 보호자 화면에도 끝나는 시각이 같이 바뀌어요.</p></div>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(3,minmax(0,1fr))", gap: 8 }}>
        {opts.map((iso) => (
          <button key={iso} type="button" aria-pressed={pick === iso} onClick={() => setPick(iso)} className="num cs-opt"
            style={{ height: 44, borderRadius: 12, fontSize: 15, fontWeight: pick === iso ? 700 : 600, color: pick === iso ? "var(--blue-ink)" : "var(--ink)", background: pick === iso ? "var(--tint)" : "transparent", boxShadow: `inset 0 0 0 ${pick === iso ? 2 : 1.5}px ${pick === iso ? "var(--blue)" : "var(--line)"}` }}>{hm(iso)}</button>
        ))}
      </div>
      <div className="row" style={{ gap: 8 }}>
        <button type="button" className="btn f1" onClick={onClose}>닫기</button>
        <button type="button" className="btn pri" style={{ flex: 2 }} disabled={m.isPending}
          onClick={() => m.mutate({ bookingId: b.id, expectedEndAt: pick }, { onSuccess: (r) => { void qc.invalidateQueries({ queryKey: ["request"] }); /* 밀린 다음 상담의 예상 시작도 새로 받는다 */ onDone?.(r.booking.expected_end_at); } })}>{m.isPending ? "알리는 중" : `${hm(pick)}으로 알리기`}</button>
      </div>
      {m.isError && <Fail>알리지 못했어요. 상담이 시작된 뒤에만 알릴 수 있어요.</Fail>}
    </>
  );
}
function DelayCard({ b, requestId }: { b: Booking; requestId: string }) {
  const [open, setOpen] = useState(false);
  return (
    <section className="card" style={{ gap: 10 }}>
      {open ? <div className="cs-in" style={{ display: "flex", flexDirection: "column", gap: 12 }}><DelayPick b={b} requestId={requestId} onClose={() => setOpen(false)} /></div> : (
        <><p className="hl">{b.expected_end_at ? `${hm(b.expected_end_at)}까지 이어서 해요` : "상담이 길어지나요?"}</p><button type="button" className="btn" onClick={() => setOpen(true)}>늦어짐 알리기</button></>
      )}
    </section>
  );
}

const REC_FAIL: Record<RecFail, string> = {
  "not-ready": "이 화상 방에서는 아직 녹음할 수 없어요. 화상 화면이 다 열린 뒤 다시 눌러 주세요.",
  blocked: "이 기기에서 소리를 녹음하지 못했어요. 화상 화면을 한 번 누른 뒤 다시 눌러 주세요.",
  unsupported: "이 브라우저는 녹음을 지원하지 않아요. 크롬이나 사파리 최신판에서 열어 주세요.",
  timeout: "녹음을 시작하지 못했어요. 다시 눌러 주세요.",
};
/* 화상 중(캔버스 Video-T): 어두운 화면, 위에 보호자·남은 시간, 끝나기 10분 전 띠 안 '늦어짐 알리기', 아래 나가기. 탭 막대는 숨긴다 */
function Call({ room, b, requestId, child, onLeave }: { room: Join; b: Booking; requestId: string; child: string | null; onLeave: () => void }) {
  const now = useNow(15_000);
  const [extendedTo, setExtendedTo] = useState(b.expected_end_at ?? null);
  const end = new Date(extendedTo ?? b.period.end).getTime();
  const left = Math.ceil((end - now) / MIN);
  const [sheet, setSheet] = useState<"delay" | "leave" | null>(null);
  /* 12/23 #681 1번(태웅님): 녹음은 선생님이 [녹음 시작]을 눌러야 켜진다(recording-status). 켜져 있을 때만 위에 '녹음 중'을 보이고,
     보호자 화면에도 같은 때만 안내가 뜬다. 녹음하지 않으면 녹음 안내는 어디에도 없다 */
  /* 12/24: '녹음 중'은 화상 방 안 녹음기가 실제로 시작된 뒤에만 켠다. 서버(동의·시간)를 먼저 묻고, 녹음기가 못 켜지면 표시를 되돌린다 */
  const [recSince, setRecSince] = useState<string | null>(null);
  const [recErr, setRecErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [recorded, setRecorded] = useState(false);
  const rec = useRecordingStatus(b.id, requestId);
  const frame = useRef<HTMLIFrameElement>(null);
  const recorder = useCallRecorder(frame, b.id, room.room_url);
  const upFront = useUploadRecording(b.id);
  const frontSent = useRef(false);
  useEffect(() => {
    /* 들어올 때 녹음기는 꺼져 있다. 지난번 창이 닫혀 '녹음 중'이 남았으면 끈다 */
    if (b.recording_started_at) rec.mutate(false);
  }, [b.id]); // eslint-disable-line react-hooks/exhaustive-deps
  /* 창이 닫혔다 다시 들어온 것이면 앞부분부터 올린다. 기기에는 한 번에 녹음 하나만 두어야 앞뒤가 섞이지 않는다 */
  const sendFront = async () => {
    if (frontSent.current) return "";
    const front = await savedRecording(b.id);
    try {
      if (front) { await upFront.mutateAsync(front); await clearRecording(b.id); }
      frontSent.current = true;
      return "";
    } catch (e) {
      return e instanceof ApiError && e.status < 500 ? why(e, "앞서 녹음한 것을 올릴 수 없어서 녹음을 켤 수 없어요.") : "앞서 녹음한 것을 먼저 올려야 해요. 인터넷을 확인하고 다시 눌러 주세요.";
    }
  };
  const toggleRec = async () => {
    setRecErr("");
    setBusy(true);
    const blocked = recSince ? "" : await sendFront();
    if (blocked) { setBusy(false); return setRecErr(blocked); }
    if (!recSince && !(await recorder.waitReady())) { setBusy(false); return setRecErr(REC_FAIL["not-ready"]); }
    try {
      if (recSince) {
        /* 멈춘 것이 확인됐을 때만 '녹음 중'을 끈다. 모르게 녹음되는 일이 없게 */
        try { await recorder.pause(); } catch { return setRecErr("녹음을 멈추지 못했어요. 아직 녹음 중일 수 있어요. 다시 눌러 주세요."); }
        setRecSince((await rec.mutateAsync(false)).recording_started_at);
      } else {
        const r = await rec.mutateAsync(true);
        try { await recorder.start(); } catch (f) {
          await rec.mutateAsync(false).catch(() => undefined);
          return setRecErr(REC_FAIL[f as RecFail] ?? REC_FAIL.timeout);
        }
        setRecorded(true);
        setRecSince(r.recording_started_at);
      }
    } catch (e) {
      setRecErr(e instanceof ApiError && e.status === 422 ? "보호자의 AI 기록 동의가 없어 녹음을 켤 수 없어요." : e instanceof ApiError && e.status === 409 ? why(e, "지금은 녹음을 켤 수 없어요. 상담 시간을 확인해 주세요.") : "녹음 상태를 바꾸지 못했어요. 다시 눌러 주세요.");
    } finally { setBusy(false); }
  };
  /* 나가면 녹음을 끝내 마지막 조각까지 기기에 적고 '녹음 중' 표시를 끈 뒤 나간다. 올리기는 나온 화면(RecordFlow)이 한다. 끄지 못해도 나가기는 막지 않는다 */
  const gone = useRef(false);
  const leave = async () => {
    gone.current = true;
    setBusy(true);
    await recorder.stop();
    if (recSince) await rec.mutateAsync(false).catch(() => undefined);
    onLeave();
  };
  /* [나가기]를 거치지 않고 떠날 때(뒤로 가기·다른 화면·창 닫기)도 녹음 표시를 끈다. 창 닫기는 keepalive로 한 번만 시도 */
  const qc = useQueryClient();
  const recRef = useRef<string | null>(recSince);
  recRef.current = busy ? "pending" : recSince; // 바꾸는 중이면 켜졌을 수도 있으니 끄는 쪽으로 본다
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    const off = () => {
      if (!recRef.current || gone.current) return;
      gone.current = true;
      api(`/api/v1/consultations/${b.id}/recording-status`, { method: "POST", body: JSON.stringify({ recording: false }), keepalive: true })
        .catch(() => undefined).finally(() => qc.invalidateQueries({ queryKey: ["request", requestId] }));
    };
    window.addEventListener("pagehide", off);
    return () => {
      window.removeEventListener("pagehide", off);
      alive.current = false;
      /* 개발 모드 StrictMode는 마운트 직후 한 번 정리했다 다시 붙인다. 다시 붙으면 끄지 않는다 */
      window.setTimeout(() => { if (!alive.current) off(); }, 0);
    };
  }, [b.id, requestId, qc]);
  /* 뒤로: 열린 시트는 닫고, 없으면 나갈지 먼저 묻는다. 잘못 눌러 상담이 끊기지 않게(#690) */
  useSheetBack(true, () => setSheet((v) => (v ? null : "leave")), true);
  useEffect(() => {
    document.documentElement.classList.add("v2-call");
    return () => document.documentElement.classList.remove("v2-call");
  }, []);
  const pill = (bg: string, fg: string, children: React.ReactNode) => (
    <span role="status" style={{ display: "inline-flex", alignItems: "center", gap: 10, height: 34, padding: "0 14px", borderRadius: 999, background: bg, color: fg, fontSize: 14, fontWeight: 600 }}>{children}</span>
  );
  return (
    <div style={{ position: "fixed", inset: 0, zIndex: 90, background: "#141C2B", color: "#fff", display: "flex", flexDirection: "column" }}>
      <div style={{ padding: "calc(16px + env(safe-area-inset-top)) 16px 10px", display: "flex", flexDirection: "column", gap: 10 }}>
        <span style={{ display: "flex", flexDirection: "column" }}>
          <b style={{ fontSize: 16 }}>{child ? `${child} 보호자` : "보호자"}</b>
          <span className="num" style={{ fontSize: 13, color: "#C9D3E6" }}>{hm(b.period.start)} ~ {hm(extendedTo ?? b.period.end)} · {left > 0 ? `${left}분 남았어요` : "끝날 시간이 지났어요"}</span>
        </span>
        <div style={{ display: "flex", justifyContent: "center", flexWrap: "wrap", gap: 8 }}>
          {recSince && <span className="cs-in">{pill("rgba(229,72,77,.18)", "#fff", <><span className="rec-dot" aria-hidden />녹음 중 · 보호자 화면에도 표시돼요</>)}</span>}
          {extendedTo
            ? <span className="cs-pop" key={extendedTo}>{pill("#E3EAFD", "#1E3FAE", <>{`${hm(extendedTo)}까지 이어서 상담해요`}<button type="button" onClick={() => setSheet("delay")} style={{ border: 0, background: "none", padding: 0, font: "inherit", fontWeight: 700, color: "#2449C9", textDecoration: "underline", cursor: "pointer" }}>바꾸기</button></>)}</span>
            : left <= 10
              ? pill("#fff", "#0B1F3A", <>{left > 0 ? `끝나기 ${left}분 전이에요` : "끝날 시간이 지났어요"}<button type="button" onClick={() => setSheet("delay")} style={{ border: 0, background: "none", padding: 0, font: "inherit", fontWeight: 700, color: "#2449C9", textDecoration: "underline", cursor: "pointer" }}>늦어짐 알리기</button></>)
              : <button type="button" onClick={() => setSheet("delay")} style={{ height: 34, padding: "0 14px", borderRadius: 999, background: "rgba(255,255,255,.14)", color: "#fff", fontSize: 14, fontWeight: 600 }}>늦어짐 알리기</button>}
        </div>
      </div>
      <iframe ref={frame} src={jitsiRoomUrl(room.room_url)} title="화상 상담" allow="camera; microphone; fullscreen; display-capture; autoplay" style={{ flex: 1, width: "100%", border: 0, background: "#0E1522", pointerEvents: sheet ? "none" : undefined }} />
      <div style={{ padding: "14px 16px calc(24px + env(safe-area-inset-bottom))", display: "flex", flexDirection: "column", alignItems: "center", gap: 10 }}>
        {recErr && <p role="alert" style={{ fontSize: 13, color: "#FFB4B6", textAlign: "center" }}>{recErr}</p>}
        <div style={{ display: "flex", gap: 28, justifyContent: "center" }}>
        <button type="button" onClick={() => void toggleRec()} disabled={busy} aria-pressed={!!recSince} style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 6, color: "#fff", fontSize: 12, fontWeight: 600 }}>
          <span style={{ width: 56, height: 56, borderRadius: "50%", background: recSince ? "#fff" : "rgba(255,255,255,.14)", color: recSince ? "#E5484D" : "#fff", display: "grid", placeItems: "center", transition: "background var(--dur-fast) var(--ease-out), color var(--dur-fast) var(--ease-out)" }}>{recSince ? <span style={{ width: 18, height: 18, borderRadius: 4, background: "#E5484D" }} /> : Ico.mic}</span>
          {busy ? "바꾸는 중" : recSince ? "녹음 멈춤" : recorded ? "이어서 녹음" : "녹음 시작"}
        </button>
        <button type="button" onClick={() => setSheet("leave")} style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 6, color: "#fff", fontSize: 12, fontWeight: 600 }}>
          <span style={{ width: 56, height: 56, borderRadius: "50%", background: "#E5484D", display: "grid", placeItems: "center" }}><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M3 15.5c5-4.6 13-4.6 18 0l-2.4 2.4-3.4-1.5v-2.6a11 11 0 0 0-6.4 0v2.6l-3.4 1.5z" /></svg></span>나가기
        </button>
        </div>
        <a href={jitsiRoomUrl(room.room_url)} target="_blank" rel="noreferrer" style={{ fontSize: 12.5, color: "#C9D3E6", textDecoration: "underline" }}>화면이 안 보이면 새 창으로 열기 · 새 창에서는 녹음이 안 돼요</a>
      </div>
      {sheet && (
        /* 12/24 QA: 폰에서 확인 창 [나가기]가 안 눌림. 확인 창이 떠 있는 동안 화상 화면은 터치를 받지 않고, 창은 맨 위 층에 둔다 */
        <div className="cs-bg" onClick={() => setSheet(null)} style={{ position: "absolute", inset: 0, zIndex: 50, background: "rgba(0,0,0,.45)", display: "flex", alignItems: "flex-end" }}>
          <section className="cs-sheet" role="dialog" aria-modal="true" aria-label={sheet === "delay" ? "늦어짐 알리기" : "상담에서 나가기"} onClick={(e) => e.stopPropagation()}
            style={{ background: "var(--card)", color: "var(--ink)", width: "100%", borderRadius: "22px 22px 0 0", padding: "18px 16px calc(30px + env(safe-area-inset-bottom))", display: "flex", flexDirection: "column", gap: 12 }}>
            {sheet === "delay"
              ? <DelayPick b={b} requestId={requestId} onClose={() => setSheet(null)} onDone={(iso) => { setExtendedTo(iso); setSheet(null); }} />
              : <><div><p className="hl">상담에서 나갈까요?</p><p className="fn">{recorded ? "녹음은 나가면 바로 올라가요. 다시 들어오면 이어서 녹음할 수 있어요. " : ""}끝나고 30분까지 다시 들어올 수 있어요.</p></div>
                  <div className="row" style={{ gap: 8 }}><button type="button" className="btn f1" onClick={() => setSheet(null)}>계속하기</button><button type="button" className="btn pri" style={{ flex: 2 }} onClick={() => void leave()} disabled={busy}>{busy ? "나가는 중" : "나가기"}</button></div></>}
          </section>
        </div>
      )}
    </div>
  );
}

/* 끝난 뒤(캔버스 After-T): 1 녹음 올리기 → 2 AI가 기록 초안 만들기 → 3 확인하고 확정하기 */
const EMPTY: NoteContent = { summary: "", parent_concerns: [], agreed_actions: [], sensitive_mentions: [], follow_up_date: null };
function Step({ k, step, title, sub }: { k: number; step: number; title: string; sub: string }) {
  const done = step > k, cur = step === k;
  return (
    <div className="li" style={{ minHeight: 60, opacity: step < k ? 0.55 : 1 }}>
      {cur && k === 2 ? <SymbolMark motion="scan" className="size-[32px]" />
        : <span className="num" aria-hidden="true" style={{ width: 24, height: 24, margin: 4, borderRadius: "50%", flex: "none", display: "grid", placeItems: "center", fontSize: 12, fontWeight: 700, background: done ? "var(--mint-tint)" : cur ? "var(--blue-fill)" : "transparent", color: done ? "var(--ok)" : cur ? "#fff" : "var(--ink2)", boxShadow: step < k ? "inset 0 0 0 1.5px var(--line)" : undefined }}>{done ? <span className="cs-pop" style={{ display: "grid" }}>{Ico.check}</span> : k}</span>}
      <span className="f1"><span style={{ display: "block", fontSize: 16, fontWeight: 600 }}>{title}</span><span className="fn" style={{ display: "block" }}>{sub}</span></span>
    </div>
  );
}
/** 서버가 준 까닭(409·422의 problem). 없으면 화면이 정한 말을 쓴다 */
const why = (e: ApiError, fallback: string) => (e.details as { problem?: string } | undefined)?.problem ?? fallback;
/* quiet: 상담 시간 중 화상에서 나오기 전에는 올릴 녹음이나 기록이 있을 때만 보인다 */
function RecordFlow({ bookingId, quiet = false }: { bookingId: string; quiet?: boolean }) {
  const q = useConsultNote(bookingId);
  const up = useUploadRecording(bookingId);
  const [upload, setUpload] = useState<{ source: "recording" | "file"; label: string }>();
  const [over, setOver] = useState(false);
  const send = (f?: File) => { if (f && !up.isPending) { setUpload({ source: "file", label: f.name }); up.mutate(f); } };
  const n = q.data;
  /* 화상 중 녹음한 것(이 기기에 모아 둔 것)은 고르지 않아도 바로 올린다. 못 올리면 남겨 두고 인터넷이 돌아오면 다시 올린다 */
  const [saved, setSaved] = useState<File | null>(null);
  useEffect(() => { void savedRecording(bookingId).then(setSaved); }, [bookingId]);
  const sendSaved = useCallback(() => {
    if (!saved || up.isPending) return;
    setUpload({ source: "recording", label: "상담 중 녹음한 것" });
    up.mutate(saved, { onSuccess: () => { void clearRecording(bookingId); setSaved(null); } });
  }, [saved, up, bookingId]);
  const noteStatus = q.isLoading ? "loading" : n?.status ?? "none";
  /* 앞부분을 정리하는 동안에는 이어 녹음한 것을 기기에 두었다가, 초안이 나오면 올린다. 서버가 앞 기록에 이어 붙인다 */
  const waiting = noteStatus === "pending" || noteStatus === "processing";
  useEffect(() => {
    if (!saved || noteStatus === "loading" || waiting || up.isPending || up.isError) return;
    if (noteStatus === "confirmed") { void clearRecording(bookingId); setSaved(null); return; } /* 이미 올라간 것 */
    sendSaved();
  }, [saved, noteStatus]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!saved || !up.isError) return;
    window.addEventListener("online", sendSaved);
    return () => window.removeEventListener("online", sendSaved);
  }, [saved, up.isError, sendSaved]);
  const upErr = up.error instanceof ApiError ? up.error : null;
  /* 서버가 받지 않는 녹음(동의를 거둠, 취소된 상담 등)은 기기에서 지울 수 있다. 두 번 눌러야 지운다 */
  const refused = !!upErr && upErr.status >= 400 && upErr.status < 500;
  const [sure, setSure] = useState(false);
  if (quiet && !saved && !n && !up.isPending) return null;
  if (q.isLoading) return <div className="card" style={{ height: 160 }} />;
  if (q.isError && q.error instanceof ApiError && q.error.status === 403) return <OnState title="예약한 선생님만 볼 수 있는 상담 기록이에요" sub="이전 담당 선생님의 상담 기록은 열 수 없어요." />;
  if (q.isError) return <LoadFail title="상담 기록을 불러오지 못했어요" onRetry={() => void q.refetch()} />;
  if (n?.status === "confirmed") return <NoteView n={n} />;

  const failed = n?.status === "failed";
  const typed = failed && !!n?.ai_original?.transcript; /* 받아쓰기는 됐고 요약만 안 됐다. 받아쓴 글을 보고 직접 적는다 */
  const step = !n || failed ? 1 : n.status === "draft" ? 3 : 2;
  return (
    <>
      {saved && (
        <section className="card" style={{ gap: 6 }} role="status">
          <p className="hl">{up.isError ? "녹음을 아직 올리지 못했어요" : waiting ? "이어서 녹음한 것이 있어요" : "상담 중 녹음한 것을 올리고 있어요"}</p>
          <p className="fn">{up.isError ? (refused ? `${why(upErr!, "지금은 올릴 수 없는 녹음이에요.")} 녹음은 이 기기에 남아 있어요.` : "녹음은 이 기기에 남아 있어요. 인터넷이 돌아오면 다시 올려요.") : waiting ? "녹음은 이 기기에 남아 있어요. 앞 녹음 정리가 끝나면 올려서 한 기록으로 이어요." : `다 올라가면 ${NOTE_AGENT}가 받아쓰고 기록 초안을 만들어요. 올라갈 때까지 이 화면을 닫지 말아 주세요.`}</p>
          {up.isError && (
            <div className="row" style={{ gap: 8 }}>
              {refused && <button type="button" className="btn f1" onClick={() => { if (!sure) return setSure(true); void clearRecording(bookingId); setSaved(null); up.reset(); }}>{sure ? "정말 지우기" : "이 기기에서 지우기"}</button>}
              <button type="button" className="btn f1" onClick={sendSaved}>다시 올리기</button>
            </div>
          )}
        </section>
      )}
      {!saved && !n && !up.isPending && <section className="card" style={{ gap: 4 }}><p className="hl">상담을 마쳤어요</p><p className="fn">녹음하지 않았다면 이대로 끝이에요. 녹음했다면 아래에 올려 주세요.</p></section>}
      {step === 1 && !saved && !(up.isPending && upload?.source === "recording") && (
        <section className="card" style={{ gap: 4 }}>
          <p className="dp" style={{ fontWeight: 700, fontSize: 17 }}>{typed ? "요약을 만들지 못했어요" : failed ? "녹음을 다시 올려 주세요" : "녹음 올리기"}</p>
          <p className="fn" style={{ marginBottom: 8 }}>{failed ? recordingFailure(n!) : `녹음 파일을 올리면 ${NOTE_AGENT}가 받아쓰고 상담 기록 초안을 만들어요. 보호자에게는 보이지 않아요.`}</p>
          <label className={`cs-drop${over ? " over" : ""}`} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); send(e.dataTransfer.files?.[0]); }}
            style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 6, padding: 20, borderRadius: 14, border: "1.5px dashed var(--line)", color: "var(--blue-ink)", fontWeight: 700, fontSize: 15, cursor: up.isPending ? "default" : "pointer" }}>
            {Ico.up}{up.isPending ? "올리는 중" : over ? "여기에 놓으세요" : "파일 고르기"}<span className="fn" style={{ fontWeight: 500 }}>mp3 · m4a · wav · webm 1개, 25MB까지<span className="cs-dragtip"> · 끌어다 놓아도 돼요</span></span>
            <input type="file" accept=".mp3,.m4a,.wav,.webm,audio/mpeg,audio/mp4,audio/wav,audio/webm" hidden disabled={up.isPending} onChange={(e) => { send(e.target.files?.[0]); e.target.value = ""; }} />
          </label>
          {up.isError && <Fail>{upErr?.status === 409 ? why(upErr, "지금은 녹음을 올릴 수 없어요. 이미 올린 녹음을 정리하고 있거나 끝난 기록이 있을 수 있어요.") : upErr?.status === 422 ? why(upErr, "mp3, m4a, wav, webm 파일 하나만 올릴 수 있어요.") : "올리지 못했어요. 다시 눌러 주세요."}</Fail>}
        </section>
      )}
      {n && <section className="card flush" aria-label="상담 기록 진행"><div className="list" role={step === 2 ? "status" : undefined}>
        <Step k={1} step={step} title="녹음 올리기" sub={step > 1 ? "올렸어요" : "상담 중 녹음한 것이나 녹음 파일 1개"} />
        <Step k={2} step={step} title={step === 2 ? `${NOTE_AGENT}가 초안 만드는 중` : `${NOTE_AGENT}가 기록 초안 만들기`} sub={step === 2 ? `${upload ? `${upload.label} · ` : ""}화면을 나가도 계속돼요` : step > 2 ? "다 만들었어요" : "받아쓰고 요약해요"} />
        <Step k={3} step={step} title="초안 확인하고 확정하기" sub="조심해서 다룰 말은 따로 보여 드려요. 확정 전엔 고칠 수 있어요." />
      </div></section>}
      {(step === 3 || typed) && n && !(saved && !up.isError) && <NoteEdit key={n.id} n={n} bookingId={bookingId} />}
    </>
  );
}

const lines = (a: string[]) => a.join("\n");
const unlines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

/* 입력 칸 묶음. 컴포넌트 안에서 만들면 글자를 칠 때마다 칸이 새로 그려져 커서가 빠져서 밖에 둔다 */
function F({ label, children }: { label: string; children: React.ReactNode }) {
  return <label style={{ display: "flex", flexDirection: "column", gap: 6 }}><span className="cap" style={{ fontWeight: 700 }}>{label}</span>{children}</label>;
}

/* 함께 정한 일 한 줄. id로 줄을 가려서, 앞줄을 지우거나 새 줄을 더해도 누가·언제가 다른 줄로 옮겨 가지 않는다 */
type ActionRow = NoteAction & { id: number };
const UNDECIDED = "미정";
const MAX_ACTIONS = 20, MAX_LINES = 20, MAX_SUMMARY = 5000; /* 서버 schemas/consultation_notes.py와 같은 한도 */
const SENSITIVE_KIND: Record<SensitiveMention["kind"], string> = { health: "건강", family: "가족", other: "기타" };
function ActionRows({ rows, onChange, ta }: { rows: ActionRow[]; onChange: (rows: ActionRow[]) => void; ta: { className: string; style: React.CSSProperties; readOnly: boolean } }) {
  const set = (id: number, part: Partial<NoteAction>) => onChange(rows.map((r) => (r.id === id ? { ...r, ...part } : r)));
  const small = { ...ta, style: { ...ta.style, minWidth: 0 } };
  return (
    <div role="group" aria-label="함께 정한 일" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <span className="cap" style={{ fontWeight: 700 }}>함께 정한 일</span>
      {rows.map((r, i) => (
        <div key={r.id} role="group" aria-label={`함께 정한 일 ${i + 1}`} style={{ display: "flex", flexDirection: "column", gap: 8, padding: 10, borderRadius: 14, boxShadow: "inset 0 0 0 1px var(--sep)" }}>
          <textarea {...ta} aria-label="무엇을" placeholder="무엇을 하기로 했나요?" rows={2} maxLength={1000} value={r.what} onChange={(e) => set(r.id, { what: e.target.value })} />
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
            <F label="누가"><input {...small} placeholder={UNDECIDED} maxLength={200} value={r.who} onChange={(e) => set(r.id, { who: e.target.value })} /></F>
            <F label="언제"><input {...small} placeholder={UNDECIDED} maxLength={200} value={r.when} onChange={(e) => set(r.id, { when: e.target.value })} /></F>
          </div>
          <button type="button" className="cap" disabled={ta.readOnly} aria-label={`함께 정한 일 ${i + 1} 지우기`} style={{ alignSelf: "flex-end", minHeight: 32, padding: "0 6px", fontWeight: 700 }} onClick={() => onChange(rows.filter((x) => x.id !== r.id))}>지우기</button>
        </div>
      ))}
      {rows.length < MAX_ACTIONS && <button type="button" className="btn sm" disabled={ta.readOnly} onClick={() => onChange([...rows, { id: Math.max(0, ...rows.map((r) => r.id)) + 1, what: "", who: "", when: "" }])}>한 줄 더하기</button>}
    </div>
  );
}

function NoteEdit({ n, bookingId }: { n: ConsultNote; bookingId: string }) {
  const base = n.content ?? EMPTY;
  const [summary, setSummary] = useState(base.summary);
  const [concerns, setConcerns] = useState(lines(base.parent_concerns));
  const [actions, setActions] = useState<ActionRow[]>(() => base.agreed_actions.map((a, id) => ({ ...a, id })));
  const [follow, setFollow] = useState(base.follow_up_date ?? "");
  const m = useEditNote(bookingId);
  const trimmed = actions.map((a) => ({ what: a.what.trim(), who: a.who.trim(), when: a.when.trim() })).filter((a) => a.what || a.who || a.when);
  /* 무엇을 할지만 비운 줄은 말없이 버리지 않고, 적거나 지우게 한다 */
  const noWhat = trimmed.some((a) => !a.what);
  const content: NoteContent = { summary: summary.trim(), parent_concerns: unlines(concerns), agreed_actions: trimmed.map((a) => ({ what: a.what, who: a.who || UNDECIDED, when: a.when || UNDECIDED })), sensitive_mentions: base.sensitive_mentions, follow_up_date: follow || null };
  const tooMany = content.parent_concerns.length > MAX_LINES;
  const ok = content.summary.length > 0 && !noWhat && !tooMany;
  // 저장·확정 응답이 와서 기준을 바꿀 때까지 보낸 기록과 입력값이 같도록 둔다.
  const ta = { className: "field", readOnly: m.isPending, style: { width: "100%", borderRadius: 12, padding: "10px 12px", fontSize: 15, lineHeight: 1.5, background: "transparent", resize: "vertical" as const } };
  return (
    <>
      <OnSay say={n.content ? "기록 초안을 확인하고 확정해 주세요." : "받아쓰기만 됐고 요약은 만들지 못했어요. 받아쓴 글을 보고 기록을 직접 적어 주세요."}>
        {base.sensitive_mentions.length > 0 && <p className="say">조심해서 다룰 말이 {base.sensitive_mentions.length}개 있어요. 아래에서 확인해 주세요.</p>}
        {n.content && recordingFailure(n) && <p className="say" role="status">{recordingFailure(n)}</p>}
        {n.ai_original?.partly_hidden && <p className="say">AI에게 시키는 말처럼 보이는 문장은 빼고 요약했어요. 받아쓴 글에서 빠진 내용이 없는지 확인해 주세요.</p>}
      </OnSay>
      {n.ai_original?.transcript && (
        <details className="card" open={!n.content} style={{ gap: 8 }}>
          <summary style={{ cursor: "pointer", fontWeight: 700, fontSize: 15, minHeight: 32 }}>받아쓴 글 보기</summary>
          <p style={{ marginTop: 8, fontSize: 14.5, lineHeight: 1.6, whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{n.ai_original.transcript}</p>
        </details>
      )}
      <section className="card" style={{ gap: 14 }}>
        {n.content && <p className="row" style={{ margin: 0, fontWeight: 700 }}>상담 기록 초안<span className="ag">{NOTE_AGENT}</span></p>}
        <F label="요약"><textarea {...ta} rows={4} maxLength={MAX_SUMMARY} value={summary} onChange={(e) => setSummary(e.target.value)} /></F>
        <F label="보호자 걱정 (한 줄에 하나)"><textarea {...ta} rows={3} value={concerns} onChange={(e) => setConcerns(e.target.value)} /></F>
        <ActionRows rows={actions} onChange={setActions} ta={ta} />
        {base.sensitive_mentions.length > 0 && (
          <div style={{ display: "flex", flexDirection: "column", gap: 6, padding: "10px 12px", borderRadius: 12, background: "var(--lav-tint)" }}>
            <span className="cap" style={{ fontWeight: 700, color: "var(--lav)" }}>조심해서 다룰 말</span>
            <ul style={{ margin: 0, paddingLeft: 18, fontSize: 14, lineHeight: 1.5 }}>{base.sensitive_mentions.map((x, i) => <li key={i}><b>{SENSITIVE_KIND[x.kind]}</b> · {x.sentence}</li>)}</ul>
          </div>
        )}
        <F label="다시 볼 날"><input type="date" className="field" readOnly={m.isPending} value={follow} onChange={(e) => setFollow(e.target.value)} style={{ height: 44, borderRadius: 12, padding: "0 12px", fontSize: 15, background: "transparent" }} /></F>
      </section>
      {tooMany && <p className="fn" role="status" style={{ textAlign: "center" }}>보호자 걱정은 {MAX_LINES}줄까지 적을 수 있어요. 지금 {content.parent_concerns.length}줄이에요.</p>}
      {noWhat && <p className="fn" role="status" style={{ textAlign: "center" }}>함께 정한 일에 무엇을 할지 적거나, 그 줄을 지워 주세요.</p>}
      <div className="row" style={{ gap: 8 }}>
        <button type="button" className="btn f1" disabled={m.isPending || !ok} onClick={() => m.mutate({ content, confirm: false }, { onSuccess: () => markDraftSaved() })}>저장</button>
        <button type="button" className="btn pri" style={{ flex: 2 }} disabled={m.isPending || !ok} onClick={() => m.mutate({ content, confirm: true }, { onSuccess: () => markDraftSaved() })}>{m.isPending ? "저장하는 중" : "확정"}</button>
      </div>
      {m.isSuccess && !m.isPending && m.data.status === "draft" && <p className="fn" role="status" style={{ textAlign: "center" }}>저장했어요. 아직 확정 전이에요.</p>}
      {m.isError && <Fail>{m.error instanceof ApiError && m.error.status === 409 ? why(m.error, "다른 곳에서 이미 확정한 기록이에요. 화면을 다시 열어 주세요.") : m.error instanceof ApiError && m.error.status === 422 ? "너무 길거나 형식이 맞지 않는 칸이 있어요. 한 줄은 1,000자, 줄은 20개까지 적을 수 있어요." : "저장하지 못했어요. 다시 눌러 주세요."}</Fail>}
    </>
  );
}

function NoteList({ title, items }: { title: string; items: React.ReactNode[] }) {
  return items.length ? <div style={{ display: "flex", flexDirection: "column", gap: 4 }}><span className="cap" style={{ fontWeight: 700 }}>{title}</span><ul style={{ margin: 0, paddingLeft: 18, lineHeight: 1.55, fontSize: 15 }}>{items.map((x, i) => <li key={i}>{x}</li>)}</ul></div> : null;
}
function NoteView({ n }: { n: ConsultNote }) {
  const c = n.content ?? EMPTY;
  const fresh = !!n.confirmed_at && Date.now() - new Date(n.confirmed_at).getTime() < 2 * MIN;
  return (
    <>
    {fresh && <OnLine motion="curious">기록을 확정했어요. 이 기록은 담임 선생님만 볼 수 있어요</OnLine>}
    <section className="card" style={{ gap: 12 }}>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
        <p className="dp" style={{ fontWeight: 700, fontSize: 17 }}>상담 기록</p>
        <span className="chip ok">확정함</span>
      </div>
      <p style={{ fontSize: 15, lineHeight: 1.55 }}>{c.summary}</p>
      <NoteList title="보호자 걱정" items={c.parent_concerns} />
      <NoteList title="함께 정한 일" items={c.agreed_actions.map((a) => <>{a.what}<span className="fn" style={{ display: "block" }}>누가 {a.who} · 언제 {a.when}</span></>)} />
      {c.follow_up_date && <p className="fn num">다시 볼 날 · {c.follow_up_date.replace(/^\d{4}-0?(\d+)-0?(\d+)$/, "$1월 $2일")}</p>}
      {n.confirmed_at && <p className="fn num">{day(n.confirmed_at)} {hm(n.confirmed_at)}에 확정했어요</p>}
    </section>
    </>
  );
}
