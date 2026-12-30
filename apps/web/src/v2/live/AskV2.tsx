import { flushSync } from "react-dom";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "@/api/client";
import { useAiAnswered, useRequest, slotLabel, TYPE_LABEL, type StaffRequest } from "@/api/requests";
import { useFollowups, useMyConsultation, useReviewList } from "@/api/reviews";
import { useStaffAsk, type ActionCard, type StaffAnswer, type StaffTask as Task } from "@/api/staff";
import { useSession } from "@/app/session";
import { useToast } from "@/components/Toast";
import { ActionCards, type ActionResult } from "./ActionCards";
import { Chev, Send } from "./Icons";
import { EvidenceChips, thisWeek, useClassId, useKids, type Evidence } from "./media";
import { togetherLine } from "./cardState";
import { Facts } from "./OnState";
import "./AskV2.css";

/**
 * AI에게 묻기(v2) = 선생님 비서. 12/21 성주 와이어프레임 그대로: 인사 → 지금 확인하면 좋은 업무 칩 → 대화.
 * 대화: 내 말 → 자료 조회 상태 → 결과 요약과 업무 카드(→ 주인 화면).
 * 온은 듣는 중(깜빡임)·생각 중(눈 굴림)·말하는 중(통통)으로 움직이고, 글은 한 글자씩 나온다. 움직임 줄이기 설정이면 바로 다 보여 준다.
 * 연결된 업무는 선생님의 확인을 거쳐 채팅에서 실행한다. 결과는 담당 화면의 같은 상태에 반영한다.
 * 직접 쓴 글은 모두 POST /staff/ask로 보내고, 업무 카드를 볼지 원 자료로 답할지는 서버의 AI가 고른다.
 */
type Turn = { id: number; q: string; log?: string; tasks?: Task[]; showCare?: boolean; a?: string; evidence?: Evidence[]; conflict?: boolean; pending?: boolean; error?: boolean; actions?: ActionCard[]; results?: Record<number, ActionResult> };
type CardItem = { id: string; kind: string; request_type?: string | null; child_name?: string | null; title: string; is_urgent?: boolean };
type NoteLine = { key: string; label: string; value: string; source?: unknown };
type Note = { id: string; child_id: string; status: string; version?: number; content?: { items: NoteLine[] }; open_checks: { id: string; problem: string; action?: string | null; sentence?: string | null }[] };
type NotePage = { items: Note[]; total: number; page: number; size: number };
const loadNotes = async (cls: string, today: string) => {
  const path = `/api/v1/daily-notes?date=${today}&classroom_id=${cls}&size=100`;
  const first = await api<NotePage>(`${path}&page=1`);
  const notes = [...first.items];
  for (let page = 2; notes.length < first.total; page++) {
    const next = await api<NotePage>(`${path}&page=${page}`);
    if (next.total !== first.total || next.page !== page || !next.items.length) throw new Error("알림장 목록을 모두 불러오지 못했어요.");
    notes.push(...next.items);
  }
  if (notes.length !== first.total || new Set(notes.map((n) => n.id)).size !== notes.length) throw new Error("알림장 목록이 바뀌었어요.");
  return notes;
};
type Cal = { date: string; title: string; conflict?: boolean };
type Mood = "idle" | "think";

const historyKey = (userId?: string) => `yuchion.ask.v2.${userId ?? "-"}`;
const readHistory = (key: string): Turn[] => {
  try {
    if (typeof window === "undefined") return [];
    const saved: unknown = JSON.parse(sessionStorage.getItem(key) ?? "[]");
    if (!Array.isArray(saved)) return [];
    return (saved as Turn[]).filter((turn) => turn && typeof turn.id === "number" && typeof turn.q === "string").slice(-20).map((turn) => turn.pending || !(turn.a || turn.tasks || turn.log) ? { ...turn, pending: false, error: true, a: "답을 받지 못했어요. 다시 시도해 주세요." } : turn);
  } catch {
    return [];
  }
};

/* 누른 뒤 결과를 받기 전에 화면을 떠났으면 다시 누르게 하지 않고 확인하라고 알린다 */
const UNKNOWN: ActionResult = { state: "stopped", text: "결과를 확인하지 못했어요. 화면에서 바뀌었는지 확인해 주세요." };
const settled = (turn: Turn): Turn => turn.results
  ? { ...turn, results: Object.fromEntries(Object.entries(turn.results).map(([i, r]): [string, ActionResult] => [i, r.state === "running" ? UNKNOWN : r])) }
  : turn;

/* 12/29 성주: 하루 순서대로. 행사 준비물은 안내 글에 있어 선생님 칩에서는 뺀다. 아이 이름은 넣지 않는다.
   fill: 서버는 한 문장만 받아 되물은 답이 이어지지 않으니, 아이와 내용을 이어 적게 앞말까지만 채운다 */
const EXAMPLE_QUESTIONS: { text: string; fill?: string; teacherOnly?: boolean; directorOnly?: boolean }[] = [
  { text: "오늘 우리 반 투약·하원 요청은?" },
  { text: "관찰 기록 남겨 줘", fill: "관찰 기록 남겨 줘: ", teacherOnly: true },
  { text: "알림장 초안 확인해 줘", teacherOnly: true },
  { text: "상담 요청 확인해 줘", teacherOnly: true },
  { text: "이번 주 행사 준비물은?", directorOnly: true },
];
export function answerTurn(r: StaffAnswer) {
  const tasks = r.task_keys?.length ? r.task_keys : undefined;
  return { tasks, showCare: r.show_care_link === true, a: tasks ? r.display_answer ?? r.answer : r.answer,
    actions: r.actions, evidence: r.evidence, conflict: r.conflict, error: false };
}
const who = (c: CardItem) => c.child_name || "반 전체";
const isConsult = (c: CardItem) => c.kind === "consult_slots" || c.kind === "consult_summary" || c.request_type === "consultation" || c.request_type === "consult";
const BACK = { back: { to: "/teacher/ask", label: "AI에게 묻기" } }; /* 글에서 뒤로 가면 이 대화로 돌아온다 */
const still = () => typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
const wait = (ms: number) => new Promise((r) => setTimeout(r, still() ? 0 : ms));

function useToday(tasks: Task[]) {
  const cls = useClassId();
  const { today } = thisWeek();
  const cards = useQuery({ enabled: tasks.includes("consult"), queryKey: ["ask-cards"], refetchOnMount: "always", queryFn: async () => {
    const path = "/api/v1/cards?filter=needs_review&size=100";
    const first = await api<{ items: CardItem[]; total: number }>(`${path}&page=1`);
    const items = [...first.items];
    for (let page = 2; items.length < first.total; page++) {
      const next = await api<{ items: CardItem[]; total: number }>(`${path}&page=${page}`);
      if (!next.items.length) throw new Error("받은 글을 모두 불러오지 못했어요.");
      items.push(...next.items);
    }
    return items;
  } });
  const notes = useQuery({ enabled: tasks.includes("notes"), queryKey: ["ask-notes", cls, today], queryFn: () => loadNotes(cls, today) });
  const cal = useQuery({ enabled: tasks.includes("today"), queryKey: ["ask-cal", today], queryFn: () => api<{ items: Cal[] }>(`/api/v1/calendar?from=${today}&to=${today}`).then((r) => r.items) });
  return { cards, notes, cal };
}

/** 온: 몸은 천천히 숨 쉬고 눈은 가끔 깜빡인다. think = 눈을 굴림 */
function OnFace({ size = 32, mood = "idle" }: { size?: number; mood?: Mood }) {
  return (
    <svg className={`face ${mood}`} width={size} height={size} viewBox="0 0 120 120" aria-hidden="true">
      <defs><linearGradient id="on-g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#3D63F2" /><stop offset="1" stopColor="#2440C8" /></linearGradient></defs>
      <g className="bd">
        <rect rx="28" width="120" height="120" fill="url(#on-g)" />
        <g transform="translate(14 16) scale(.92)">
          <path d="M50 43 V50 M10 50 H90 M22 66 V90 H86" stroke="#fff" strokeWidth="16" fill="none" strokeLinecap="round" strokeLinejoin="round" />
          <circle cx="50" cy="20" r="16" fill="#fff" stroke="#fff" strokeWidth="12.5" />
          <g className="pu"><circle cx="44" cy="21" r="7.2" fill="#0B1F3A" /><circle cx="46.4" cy="18" r="2.1" fill="#fff" /></g>
        </g>
      </g>
    </svg>
  );
}

/** 한 글자씩 쓰기. 읽기 프로그램에는 처음부터 전체 문장을 준다 */
function Typed({ text, onDone, speed = 22 }: { text: string; onDone?: () => void; speed?: number }) {
  const [n, setN] = useState(() => (still() ? text.length : 0));
  const done = useRef(onDone);
  done.current = onDone;
  useEffect(() => {
    if (n >= text.length) { done.current?.(); return; }
    const step = Math.max(1, Math.ceil(text.length / 60)); // 긴 답도 1.5초 안쪽
    const id = setTimeout(() => setN((v) => Math.min(text.length, v + step)), speed);
    return () => clearTimeout(id);
  }, [n, text, speed]);
  return (
    <>
      <span aria-hidden="true" className={n < text.length ? "caret" : undefined}>{text.slice(0, n)}</span>
      <span className="sr-only">{text}</span>
    </>
  );
}

const Dots = () => <div className="bub ans in" aria-label="온이 입력하고 있어요" role="status"><span className="dots"><i /><i /><i /></span></div>;

/** 온의 말 묶음. 얼굴은 맨 위에 한 번만 있다 */
const OnGroup = ({ children }: { children: React.ReactNode }) => <div className="col in" style={{ gap: 8, width: "100%", minWidth: 0, alignItems: "flex-start" }}>{children}</div>;

export default function AskV2() {
  const { user, role } = useSession();
  const call = role === "director" ? "원장님" : "선생님";
  /* 원장님은 반 화면(알림장·상담)이 없어서 원 일정과 묻는 말 예시만 둔다. 서버도 원장님께는 나머지 카드를 고르지 않는다 */
  const examples = EXAMPLE_QUESTIONS.filter((x) => (role === "director" ? !x.teacherOnly : !x.directorOnly));
  const storeKey = historyKey(user?.id);
  const [turns, setTurns] = useState<Turn[]>(() => readHistory(storeKey));
  const recentAi = useAiAnswered(role === "teacher" && turns.length === 0);
  const [text, setText] = useState("");
  const [again, setAgain] = useState(false); /* 확인 카드에서 [고치기]를 누른 뒤, 다음 말을 보낼 때까지 */
  const seq = useRef(0);
  const loadedKey = useRef(storeKey);
  const body = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLFormElement>(null);
  const questionInput = useRef<HTMLInputElement>(null);
  const end = useRef<HTMLDivElement>(null);
  /* 모바일 키보드가 visual viewport를 줄이면 입력창도 키보드 위로 올린다. */
  useEffect(() => {
    const viewport = window.visualViewport;
    const form = composer.current;
    if (!viewport || !form) return;
    const update = () => {
      const keyboard = Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop);
      form.style.setProperty("--ask-keyboard-offset", `${keyboard}px`);
    };
    update();
    viewport.addEventListener("resize", update);
    viewport.addEventListener("scroll", update);
    window.addEventListener("resize", update);
    return () => {
      viewport.removeEventListener("resize", update);
      viewport.removeEventListener("scroll", update);
      window.removeEventListener("resize", update);
      form.style.removeProperty("--ask-keyboard-offset");
    };
  }, []);
  /* 글을 열기 전에 보던 자리. 답 카드를 다시 불러오는 동안 높이가 바뀌므로, 손을 대기 전까지 그 답을 같은 높이에 맞춘다 */
  const atKey = `${storeKey}.at`;
  const [saved] = useState(() => { try { return JSON.parse(sessionStorage.getItem(atKey) ?? "null") as { id: string; top: number } | null; } catch { return null; } });
  const seen = useRef(saved);
  const count = useRef(turns.length);
  const toSeen = () => {
    const el = seen.current && body.current?.querySelector(`[data-turn="${seen.current.id}"]`);
    if (!el || !seen.current) return false;
    const main = el.closest(".main") as HTMLElement | null;
    const scroller = main && main.scrollHeight > main.clientHeight + 1 && getComputedStyle(main).overflowY !== "visible" ? main : document.scrollingElement;
    if (scroller) scroller.scrollTop += el.getBoundingClientRect().top - seen.current.top;
    return true;
  };
  useEffect(() => {
    try { sessionStorage.removeItem(atKey); } catch { /* 저장소를 못 쓰면 맨 아래를 보인다 */ }
    const stop = () => { seen.current = null; };
    const on = ["wheel", "touchstart", "keydown", "pointerdown"] as const;
    on.forEach((e) => window.addEventListener(e, stop, { passive: true }));
    return () => on.forEach((e) => window.removeEventListener(e, stop));
  }, [atKey]);
  const keep = (e: React.MouseEvent) => {
    const turn = (e.target as HTMLElement).closest("a") && (e.target as HTMLElement).closest<HTMLElement>("[data-turn]");
    if (turn) try { sessionStorage.setItem(atKey, JSON.stringify({ id: turn.dataset.turn, top: turn.getBoundingClientRect().top })); } catch { /* 저장을 못 하면 맨 아래로 돌아온다 */ }
  };
  /* 답이 자라는 동안 맨 아래를 따라간다(위로 올려 읽는 중이면 따라가지 않음) */
  useEffect(() => {
    const el = body.current;
    if (!el) return;
    const ro = new ResizeObserver(() => {
      if (toSeen()) return;
      const sc = el.closest(".main") as HTMLElement | null;
      const near = !sc || sc.scrollHeight - sc.scrollTop - sc.clientHeight < 220;
      if (near && sc) sc.scrollTop = sc.scrollHeight;
      else if (near) end.current?.scrollIntoView({ behavior: "auto", block: "end" });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  useEffect(() => {
    if (!turns.length) return;
    if (count.current !== turns.length) seen.current = null; /* 새로 물으면 맨 아래 답을 따라간다 */
    count.current = turns.length;
    const frame = requestAnimationFrame(() => {
      if (toSeen()) return;
      const scroller = body.current?.closest(".main") as HTMLElement | null;
      if (scroller) scroller.scrollTop = scroller.scrollHeight;
      else end.current?.scrollIntoView({ behavior: "auto", block: "end" });
    });
    return () => cancelAnimationFrame(frame);
  }, [turns.length]);
  useEffect(() => {
    if (loadedKey.current !== storeKey) {
      loadedKey.current = storeKey;
      setTurns(readHistory(storeKey));
      return;
    }
    seq.current = Math.max(seq.current, ...turns.map((turn) => turn.id));
    try {
      const saved = turns.map((turn) => turn.pending ? { ...turn, pending: false, error: true, a: "답을 받지 못했어요. 다시 시도해 주세요." } : settled(turn)).slice(-20);
      sessionStorage.setItem(storeKey, JSON.stringify(saved));
    } catch {
      // 저장을 못 해도 현재 대화는 계속 볼 수 있다.
    }
  }, [storeKey, turns]);
  const busy = turns.some((t) => t.pending);
  const addTurn = (turn: Turn) => setTurns((v) => [...v, turn].slice(-20));
  const nextId = () => { seq.current = Math.max(seq.current, ...turns.map((turn) => turn.id)); return ++seq.current; };
  const ask = async (q: string) => {
    const t = q.trim();
    if (!t || busy) return;
    setText("");
    setAgain(false);
    const id = nextId();
    addTurn({ id, q: t, pending: true });
    const put = (x: Partial<Turn>) => setTurns((v) => v.map((o) => (o.id === id ? { ...o, ...x, pending: false } : o)));
    await fetchAnswer(t, put);
  };
  /* 답까지 20초를 넘길 때가 있어 90초를 기다린다(api/staff.ts) */
  const staffAsk = useStaffAsk();
  const fetchAnswer = async (q: string, put: (result: Partial<Turn>) => void) => {
    try {
      const [r] = await Promise.all([staffAsk.mutateAsync(q), wait(700)]);
      put(answerTurn(r));
    } catch {
      put({ a: "답을 가져오지 못했어요.", error: true });
    }
  };
  const retry = (id: number) => {
    const turn = turns.find((item) => item.id === id);
    if (!turn || busy) return;
    setTurns((v) => v.map((item) => item.id === id ? { ...item, a: undefined, evidence: undefined, pending: true, error: false } : item));
    void fetchAnswer(turn.q, (result) => setTurns((v) => v.map((item) => item.id === id ? { ...item, ...result, pending: false } : item)));
  };
  return (
    <>
      {turns.length > 0
        ? <header className="askhd ask"><OnFace size={44} mood={busy ? "think" : "idle"} /><h1>AI에게 묻기</h1><button type="button" aria-label="대화 지우기" disabled={busy} onClick={() => setTurns([])}>지우기</button></header>
        : <header className="hd"><div className="f1"><h1>AI에게 묻기</h1></div></header>}
      <main className="main ask" style={{ gap: 14, paddingBottom: 170 }}>
        <div ref={body} className="col" style={{ gap: 14 }} onClickCapture={keep}>
          {turns.length === 0 && <section aria-label="AI 질문 안내" style={{ display: "flex", flexDirection: "column", gap: 12, padding: "4px 2px 0" }}>
            <div className="row" style={{ gap: 12, alignItems: "center" }}>
              <OnFace size={48} mood="idle" />
              <p style={{ fontFamily: "var(--disp)", fontSize: 20, fontWeight: 700, lineHeight: 1.35 }}>{call}, 오늘 무엇을 도와드릴까요?</p>
            </div>
            <details className="card" style={{ padding: "10px 12px", gap: 8 }}>
              <summary style={{ cursor: "pointer", fontSize: 13, fontWeight: 700 }}>AI와 무엇을 함께할 수 있나요?</summary>
              <p className="fn">“이번 주 행사 준비물은?”처럼 물으면 필요한 자료를 찾아 답해요. 연결된 일은 말로 시킬 수도 있어요.</p>
              {role !== "director" && <p className="fn">“우유 대신 두유 마시는 아이 있어?”처럼 물으면 보호자가 적어 준 챙길 것에서 찾아요.</p>}
              <p className="fn">“해 드릴까요?”라는 확인 카드에서 [네]를 누르면 이 대화에서 완료해요. 바꾸려면 [고치기]를 눌러 다시 말씀해 주세요.</p>
            </details>
            {recentAi.data && recentAi.data.length > 0 && <section className="card" aria-label="AI가 이미 보낸 안내" style={{ gap: 6 }}>
              <p className="ct" style={{ margin: 0 }}>AI가 이미 보낸 안내</p>
              <p className="fn" style={{ margin: 0 }}>선생님 확인 없이 바로 안내한 글이에요.</p>
              <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>{recentAi.data.slice(0, 2).map((item) => <AiSent key={item.id} item={item} />)}</ul>
              {recentAi.data.length > 2 && <Link to="/teacher/inbox?tab=ai" state={BACK} className="fn">보낸 안내 더 보기</Link>}
            </section>}
          </section>}
          {turns.map((t) => (
            <div key={t.id} data-turn={t.id} className="col" style={{ gap: 10 }}>
              {t.log ? <OnGroup><div className="bub ans in">{t.log}</div></OnGroup> : <>
                <div className="bub me in">{t.q}</div>
                {t.tasks && <TaskReply tasks={t.tasks} />}
                {!!(!t.tasks || t.a || t.showCare || t.actions?.length || t.evidence?.length) && <Answer turn={t} onRetry={retry} onResult={(i, r) => setTurns((v) => v.map((o) => o.id === t.id ? { ...o, results: { ...o.results, [i]: r } } : o))} onOther={() => { setText(t.q); setAgain(true); requestAnimationFrame(() => questionInput.current?.focus()); }} />}
              </>}
            </div>
          ))}
          <div ref={end} />
        </div>
      </main>
      <form ref={composer} className="bbar ask ask-composer" style={{ display: "flex", flexDirection: "column", gap: 8 }} onSubmit={(e) => { e.preventDefault(); if (!busy) ask(text); }}>
        {turns.length === 0 && <>
        <p className="fn" style={{ margin: 0 }}>질문 예시 · 누르면 입력창에 채워져요</p>
        <div role="group" aria-label="질문 예시" style={{ display: "flex", gap: 6, overflowX: "auto", scrollbarWidth: "none", margin: "0 -16px", padding: "0 16px" }}>
          {examples.map(({ text: question, fill = question }) => <button key={question} type="button" className="pill chipb" style={{ height: 34, fontSize: 13, flex: "none" }} onClick={() => { flushSync(() => setText(fill)); questionInput.current?.focus(); questionInput.current?.setSelectionRange(fill.length, fill.length); }} aria-label={`${question} 입력창에 채우기`}>{question}</button>)}
        </div>
        </>}
        <div className="inp" style={{ paddingLeft: 6, paddingRight: 6, gap: 6 }}>
          <input ref={questionInput} value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} placeholder={again ? "요청을 고쳐서 보내 주세요" : "궁금한 것이나 부탁할 일을 적어 주세요"} aria-label="궁금한 것이나 부탁할 일" style={{ flex: 1, minWidth: 0, background: "transparent", border: 0, outline: "none", font: "inherit", color: "var(--ink)" }} />
          <button type="submit" className={`go${text.trim() && !busy ? "" : " off"}`} aria-label="보내기" disabled={busy}><Send /></button>
        </div>
      </form>
    </>
  );
}

/** 묻는 말의 답: 입력 중 → 한 글자씩 → 근거 */
function Answer({ turn, onRetry, onResult, onOther }: { turn: Turn; onRetry: (id: number) => void; onResult: (index: number, r: ActionResult) => void; onOther: () => void }) {
  const base = useSession().role === "director" ? "/director" : "/teacher";
  const [typed, setTyped] = useState(turn.a === "");
  if (turn.pending || turn.a === undefined) return <OnGroup><Dots /></OnGroup>;
  return (
    <OnGroup>
      {turn.conflict && <span className="chip ai in">자료끼리 내용이 달라요</span>}
      {turn.a && <div className="bub ans in" style={{ whiteSpace: "pre-line" }}><Typed text={turn.a} onDone={() => setTyped(true)} /></div>}
      {typed && turn.evidence && turn.evidence.length > 0 && <div className="in"><EvidenceChips items={turn.evidence} /></div>}
      {typed && turn.actions && turn.actions.length > 0 && <ActionCards cards={turn.actions} results={turn.results} onResult={onResult} onOther={onOther} />}
      {typed && turn.showCare && <Link to={`${base}/care`} className="pill chipb in">오늘 케어 열기</Link>}
      {turn.error && <button type="button" className="pill chipb in" onClick={() => onRetry(turn.id)}>다시 시도</button>}
    </OnGroup>
  );
}

type Row = { id: string; child: string; title: string; line: string; to: string; consultSlots?: boolean };
/** say = 답 한 문장. 카드에는 여는 줄(rows)이나 값(facts)만 두고, 단추는 처리하는 화면으로 간다. title이 없으면 카드 없이 갈 곳만 */
type Result = { key: string; say: string; title?: string; go?: string; to: string; rows?: Row[]; facts?: [string, string][]; lines?: string[] };

type ConsultCard = {
  card: { version: number; status: string; kind: string; my_turn?: boolean; assignee?: { role?: string } | null };
  request: { status?: string } | null;
  parent_choices: { slot_id: number; period: { start: string; end: string }; room: string }[];
  requested_mode?: "in_person" | "video" | null;
};

function ConsultChoice({ id, to }: { id: string; to: string }) {
  const qc = useQueryClient();
  const toast = useToast();
  const detail = useQuery({ queryKey: ["v2-card", id], queryFn: () => api<ConsultCard>(`/api/v1/cards/${id}`), refetchOnMount: "always" });
  const d = detail.data;
  const mine = useMyConsultation(d?.parent_choices.length ? id : undefined, d?.card.version);
  const reviews = useReviewList(d?.parent_choices.length ? id : false);
  const review = reviews.data?.find((r) => r.target.card_id === id);
  const [chosen, setChosen] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState(false);
  const choices = d?.parent_choices ?? [];
  const picked = choices.some((c) => c.slot_id === chosen) ? chosen : choices[0]?.slot_id;
  const canBook = !!d && choices.length > 0 && !done && d.card.kind === "consult_slots" && d.card.status === "pending"
    && d.request?.status === "awaiting_review" && d.card.my_turn !== false && d.card.assignee?.role !== "director"
    && mine.data !== undefined && mine.data !== null && !mine.isFetching && !mine.isError
    && !reviews.isFetching && !reviews.isError && !review;
  const book = async () => {
    if (!canBook || picked === undefined || busy || !d) return;
    setBusy(true); setError("");
    try {
      await api(`/api/v1/cards/${id}/bookings`, { method: "POST", body: JSON.stringify({ version: d.card.version, slot_id: picked }) });
      setDone(true);
      toast({ kind: "ok", title: "상담 시간을 확정했어요" });
      await qc.invalidateQueries({ queryKey: ["ask-cards"] });
      await qc.invalidateQueries({ queryKey: ["v2-inbox"] });
      await qc.invalidateQueries({ queryKey: ["v2-card", id] });
    } catch (e) {
      setError(e instanceof ApiError && e.status < 500 ? e.message : "시간을 확정하지 못했어요. 다시 확인해 주세요.");
      if (e instanceof ApiError && e.status === 409) void detail.refetch();
    } finally { setBusy(false); }
  };
  if (detail.isError) return <p role="alert" className="fn">시간을 불러오지 못했어요. <button type="button" className="pill chipb" onClick={() => void detail.refetch()}>다시 불러오기</button></p>;
  if (detail.isLoading) return <p className="fn">보호자가 고른 시간을 불러오고 있어요.</p>;
  if (done) return <p role="status" className="fn">상담 시간을 확정했어요. <Link to={to} state={BACK}>상담 보기</Link></p>;
  if (!choices.length) return <p className="fn">아직 보호자가 고른 시간이 없어요. <Link to={to} state={BACK}>글 보기</Link></p>;
  return <div className="col" style={{ gap: 10, padding: "8px 0 12px" }}>
    <div role="radiogroup" aria-label="보호자가 고른 상담 시간" className="col" style={{ gap: 8 }}>
      {choices.map((c) => <label key={c.slot_id} className="row" style={{ gap: 10, alignItems: "center", minHeight: 44 }}>
        <input type="radio" name={`ask-slot-${id}`} checked={picked === c.slot_id} onChange={() => setChosen(c.slot_id)} disabled={!canBook} style={{ width: 20, height: 20, accentColor: "var(--blue)" }} />
        <span className="f1" style={{ fontSize: 14 }}><b>{slotLabel(c.period)}</b><span className="fn" style={{ display: "block" }}>{d?.requested_mode === "video" ? "화상 상담" : c.room ? `${c.room} · 대면 상담` : "대면 상담"}</span></span>
      </label>)}
    </div>
    {canBook && <button type="button" className="btn pri" disabled={busy} onClick={() => void book()}>{busy ? "확정 중이에요" : "이 시간으로 확정"}</button>}
    {!canBook && <p className="fn">{review ? "시간을 확정하기 전에 확인할 일이 있어요." : mine.data === null ? "담당 선생님만 확정할 수 있어요." : "현재 상태를 확인한 뒤 시간을 확정할 수 있어요."} <Link to={to} state={BACK}>글에서 확인</Link></p>}
    {error && <p role="alert" className="fn">{error}</p>}
  </div>;
}

function AiSent({ item }: { item: StaffRequest }) {
  const detail = useRequest(item.id);
  const answer = detail.data?.messages.filter((m) => m.sender_type === "agent").at(-1)?.body;
  return <li className="col" style={{ gap: 4, padding: "9px 0", borderTop: "1px solid var(--fill2)" }}>
    <b style={{ fontSize: 14 }}>{item.child_name ? `${item.child_name} 보호자 · ` : ""}{item.title ?? TYPE_LABEL[item.type] ?? "문의"}</b>
    {answer ? <p style={{ margin: 0, fontSize: 14, whiteSpace: "pre-wrap" }}>AI가 보낸 답변: {answer}</p> : <span className="fn">{detail.isError ? "보낸 답변을 불러오지 못했어요." : "보낸 답변을 불러오고 있어요."}</span>}
    <Link to={`/teacher/inbox/ai/${item.id}`} state={BACK} className="fn">주고받은 글 보기</Link>
  </li>;
}

/**
 * 맡긴 일 답. 조회 중에는 실제 요청 상태를 보여 주고, 조회가 끝난 뒤 결과 카드를 보여 준다.
 */
function TaskReply({ tasks }: { tasks: Task[] }) {
  const director = useSession().role === "director";
  const { cards, notes, cal } = useToday(tasks);
  const mixed = useFollowups(tasks.includes("consult"));
  const aiSent = useAiAnswered(!director && (tasks.includes("consult") || tasks.includes("left")));
  const kids = useKids(tasks.includes("notes"));
  const ready = !((tasks.includes("consult") && (cards.isFetching || mixed.loading)) || (tasks.includes("notes") && (notes.isFetching || kids.isFetching)) || (tasks.includes("today") && cal.isFetching));
  const failed = (tasks.includes("consult") && (cards.isError || mixed.failed)) || (tasks.includes("notes") && (notes.isError || kids.isError)) || (tasks.includes("today") && cal.isError);
  const possessive = (name: string) => {
    const last = name.charCodeAt(name.length - 1) - 0xac00;
    const hasFinal = last >= 0 && last <= 11171 && last % 28 !== 0;
    return `${name}${hasFinal ? "이" : ""}의`;
  };
  const make = (t: Task): Result => {
    if (t === "today") {
      const items = cal.data ?? [];
      const odd = items.filter((e) => e.conflict).length;
      const to = `${director ? "/director" : "/teacher"}/calendar?date=${thisWeek().today}`;
      if (!items.length) return { key: t, say: "오늘 잡힌 원 일정은 없어요.", go: "일정 열기", to };
      return { key: t, say: `오늘 원 일정은 ${items.length}개예요.${odd ? ` 날짜가 다른 자료가 ${odd}개 있어요.` : ""}`, title: "오늘 일정", lines: items.slice(0, 3).map((e) => e.title), go: "일정 열기", to };
    }
    /* 서버가 아직 '남은 업무'로 답할 때가 있다. 여기에는 할 일을 두지 않고 받은함으로 보낸다(12/28) */
    if (t === "left") return { key: t, say: "보호자 글은 받은함에서 확인해 주세요.", go: "받은함 열기", to: "/teacher/inbox" };
    if (t === "notes") {
      const all = notes.data ?? [];
      if (!all.length) return { key: t, say: "오늘 알림장 초안이 아직 없어요.", go: "알림장 열기", to: "/teacher/notes" };
      const needs = all.filter((n) => n.status === "needs_check" && n.open_checks.length > 0);
      const sent = all.filter((n) => n.status === "sent").length;
      if (sent === all.length) return { key: t, say: `오늘 알림장은 ${sent}명 모두 보냈어요.`, title: "오늘 알림장", facts: [["보낸 알림장", `${sent}명`]], go: "보낸 알림장 보기", to: "/teacher/notes/sent" };
      const names = needs.map((note) => kids.data?.find((kid) => kid.id === note.child_id)?.display_name).filter((name): name is string => !!name);
      const say = !needs.length ? "초안을 모아 봤어요. 따로 확인을 부탁한 초안은 없어요."
        : names.length === needs.length ? `${names.slice(0, 2).map(possessive).join(", ")}${names.length > 2 ? ` 외 ${names.length - 2}명` : ""} 초안은 확인이 필요해요.`
          : `${needs.length}명 초안은 확인이 필요해요.`;
      /* 기록이 없는 아이 수는 서버가 주지 않아 적지 않는다 */
      return { key: t, say, title: "오늘 알림장", facts: [["확인할 초안", `${needs.length}명`], sent ? ["보낸 알림장", `${sent}명`] : ["그 밖의 초안", `${all.length - needs.length}명`]], go: "알림장 열기", to: "/teacher/notes/check" };
    }
    /* 상담 글과, 다른 글에 섞인 상담 부탁. 처리는 그 글에서 하므로 건마다 그 글을 연다 */
    const asks = mixed.mixed.filter((r) => r.target.work_type === "consultation");
    const items: Row[] = [
      ...(cards.data ?? []).filter(isConsult).map((c) => ({ id: c.id, child: c.child_name ?? "", title: `${who(c)} 상담`, to: `/teacher/inbox/${c.id}`, consultSlots: c.kind === "consult_slots", line: c.kind === "consult_summary" ? "최근 관찰기록 정리 완료" : c.kind === "consult_slots" ? "보호자가 고른 시간을 확정해 주세요" : "확인할 글이 있어요" })),
      ...asks.map((r) => {
        const c = mixed.cardOf(r), said = r.request_preview, line = togetherLine(c?.request_type, r.target.work_type);
        return { id: r.id, child: r.child_name ?? "", title: said ? `“${said}${said.length >= 40 ? "…" : ""}”` : `${r.child_name || "보호자"} 상담`, line, to: c ? `/teacher/inbox/${c.id}` : `/teacher/home?review=${r.id}` };
      }),
    ];
    const n = items.length;
    if (!n) return { key: t, say: "지금 확인할 상담 요청은 없어요.", go: "상담 열기", to: "/teacher/consults" };
    const child = items.every((x) => x.child && x.child === items[0].child) ? items[0].child : "";
    const what = asks.length === n ? "상담 부탁이 있어요." : "상담으로 확인할 일이 있어요.";
    const say = `${child ? `${child} 보호자 글` : "보호자 글"}${n > 1 ? ` ${n}건` : ""}에 ${what}${n > 1 ? " 어떤 글부터 볼까요?" : ""}`;
    /* 아이가 여럿이면 줄마다 누구 글인지 적는다 */
    const rows = items.slice(0, 3).map((x) => (child || !x.child || x.title.startsWith(x.child) ? x : { ...x, line: `${x.child} 보호자 · ${x.line}` }));
    return { key: t, say, title: "상담", rows, go: n > 3 ? "받은함에서 더 보기" : undefined, to: "/teacher/inbox" };
  };
  const results = ready && !failed ? tasks.map(make) : [];
  const steps = tasks.map((task) => task === "today" ? { name: "원 일정", what: "오늘 일정 조회", done: cal.isSuccess && !cal.isFetching }
    : task === "notes" ? { name: "알림장", what: "오늘 초안 조회", done: notes.isSuccess && !notes.isFetching }
      : task === "consult" ? { name: "상담", what: "상담 요청 조회", done: cards.isSuccess && !cards.isFetching && !mixed.loading }
        : { name: "받은함", what: "가는 길 확인", done: true });

  if (failed) return <OnGroup><div className="col" style={{ alignItems: "flex-start", gap: 8 }}><div className="bub ans in" role="alert">업무를 불러오지 못했어요.</div><button type="button" className="pill chipb" onClick={() => { if (tasks.includes("consult")) { void cards.refetch(); mixed.refetch(); } if (tasks.includes("notes")) { void notes.refetch(); void kids.refetch(); } if (tasks.includes("today")) void cal.refetch(); }}>다시 불러오기</button></div></OnGroup>;
  return (
    <OnGroup>
      {/* 찾아서 보여 준 것뿐이라 준비했다거나 처리했다고 말하지 않는다 */}
      <div className="bub ans in" style={{ whiteSpace: "pre-line" }}>{ready ? results.map((r) => r.say).join("\n") : "필요한 자료를 불러오고 있어요."}</div>
      {!ready && (
        <ul aria-live="polite" className="in" style={{ listStyle: "none", margin: 0, padding: "2px 4px", display: "flex", flexDirection: "column", gap: 8 }}>
          {steps.map(({ name, what, done }) => (
              <li key={`${name}${what}`} style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 14, color: done ? "var(--ink)" : "var(--ink2)" }}>
                {done ? (
                  <span className="tick" aria-hidden="true" style={{ width: 18, height: 18, borderRadius: 9, flex: "none", display: "grid", placeItems: "center", background: "var(--mint-tint)", color: "var(--ok)" }}>
                    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round"><path d="M20 6 9 17l-5-5" /></svg>
                  </span>
                ) : <span className="spin" aria-hidden="true" style={{ flex: "none" }} />}
                <span>{name && <b style={{ fontWeight: 700 }}>{name}</b>}{name && " · "}{what}</span>
                <span className="sr-only">{done ? "끝남" : "진행 중"}</span>
              </li>
          ))}
        </ul>
      )}
      {results.map((r, i) => (r.title ? (
        <section key={r.key} className="card in oncard" aria-label={r.title} style={{ width: "100%", animationDelay: `${i * 120}ms` }}>
          {!r.rows && <p className="ct" style={{ margin: 0 }}>{r.title}</p>}
          {r.rows && <div className="list">{r.rows.map((x) => (
            <div key={x.id}>
              <Link to={x.to} state={BACK} className="li" style={{ minHeight: 56, gap: 10, padding: "8px 0" }}>
                <span className="f1" style={{ minWidth: 0 }}><b style={{ display: "block", fontSize: 15, fontWeight: 700, overflowWrap: "anywhere" }}>{x.title}</b><span style={{ fontSize: 14, color: "var(--ink2)", lineHeight: 1.45 }}>{x.line}</span></span>
                <span className="chev"><Chev /></span>
              </Link>
              {x.consultSlots && <ConsultChoice id={x.id} to={x.to} />}
            </div>
          ))}</div>}
          {r.lines?.map((x, k) => <p key={k} style={{ margin: 0, fontSize: 15 }}>{x}</p>)}
          {r.facts && <Facts rows={r.facts} />}
          {r.go && <div className="bt"><Link to={r.to} className={`btn ${r.rows ? "gray" : "pri"}`}>{r.go}</Link></div>}
        </section>
      ) : r.go && <Link key={r.key} to={r.to} className="pill chipb in">{r.go}</Link>))}
      {!director && (tasks.includes("consult") || tasks.includes("left")) && aiSent.data && aiSent.data.length > 0 && <section className="card in oncard" aria-label="AI가 이미 보낸 안내" style={{ width: "100%" }}>
        <p className="ct" style={{ margin: 0 }}>AI가 이미 보낸 안내</p>
        <p className="fn" style={{ margin: 0 }}>확인이 필요한 상담과 별도로, AI가 바로 안내하고 끝낸 글이에요.</p>
        <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>{aiSent.data.slice(0, 3).map((item) => <AiSent key={item.id} item={item} />)}</ul>
        {aiSent.data.length > 3 && <Link to="/teacher/inbox?tab=ai" state={BACK} className="fn">보낸 안내 더 보기</Link>}
      </section>}
    </OnGroup>
  );
}
