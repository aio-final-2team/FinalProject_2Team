import { flushSync } from "react-dom";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import * as ReactQuery from "@tanstack/react-query";
import type { WaitingState } from "@/api/requests";
import { api } from "@/api/client";
import { useFollowups } from "@/api/reviews";
import { useStaffAsk, type ActionCard, type StaffAnswer, type StaffConversation, type StaffQuestion, type StaffTask as Task } from "@/api/staff";
import { useSession } from "@/app/session";
import { ActionCards, type ActionResult } from "./ActionCards";
import { Chev, Send } from "./Icons";
import { EvidenceChips, thisWeek, useClassId, useKids, type Evidence } from "./media";
import { consultResults, loadAskCards, loadConsultRequests } from "./askConsult";
import { Facts } from "./OnState";
import "./AskV2.css";

const { useQuery } = ReactQuery;

/**
 * AI에게 묻기(v2) = 선생님 비서. 12/21 성주 와이어프레임 그대로: 인사 → 지금 확인하면 좋은 업무 칩 → 대화.
 * 대화: 내 말 → 자료 조회 상태 → 결과 요약과 업무 카드(→ 주인 화면).
 * 온은 평소에는 눈을 깜빡이고, 답을 기다리는 동안(점점점)에만 눈을 굴린다. 답이 오면 전체를 한 번에 보인다(12/30 성주).
 * 연결된 업무는 선생님의 확인을 거쳐 채팅에서 실행한다. 결과는 담당 화면의 같은 상태에 반영한다.
 * 직접 쓴 글은 모두 POST /staff/ask로 보내고, 업무 카드를 볼지 원 자료로 답할지는 서버의 AI가 고른다.
 */
type Turn = { id: number; q: string; day?: string; log?: string; tasks?: Task[]; snapshot?: Result[]; showCare?: boolean; a?: string; contextAnswer?: string; contextToken?: string; evidence?: Evidence[]; conflict?: boolean; pending?: boolean; error?: boolean; actions?: ActionCard[]; results?: Record<number, ActionResult> };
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

const historyKey = (userId: string) => `yuchion.ask.v2.${userId}`;
const readHistory = (key: string, today: string): Turn[] => {
  try {
    if (typeof window === "undefined") return [];
    const saved: unknown = JSON.parse(sessionStorage.getItem(key) ?? "[]");
    if (!Array.isArray(saved)) return [];
    const valid = (saved as Turn[])
      .filter((turn) => turn && typeof turn.id === "number" && typeof turn.q === "string")
      .filter((turn) => typeof turn.day !== "string" || turn.day === today);
    if (saved.length > 0 && valid.length === 0) {
      try {
        sessionStorage.removeItem(key);
        sessionStorage.removeItem(`${key}.at`);
      } catch { /* 무시 */ }
      return [];
    }
    return valid.slice(-20).map((turn) => {
      const normalized = turn.day === undefined && turn.snapshot ? { ...turn, snapshot: undefined } : turn;
      return normalized.pending || !(normalized.a || normalized.tasks || normalized.log)
        ? { ...normalized, pending: false, error: true, a: "답을 받지 못했어요. 다시 시도해 주세요." }
        : normalized;
    });
  } catch {
    return [];
  }
};

/* 누른 뒤 결과를 받기 전에 화면을 떠났으면 다시 누르게 하지 않고 확인하라고 알린다 */
const UNKNOWN: ActionResult = { state: "stopped", text: "결과를 확인하지 못했어요. 화면에서 바뀌었는지 확인해 주세요." };
const settled = (turn: Turn): Turn => turn.results
  ? { ...turn, results: Object.fromEntries(Object.entries(turn.results).map(([i, r]): [string, ActionResult] => [i, r.state === "running" ? UNKNOWN : r])) }
  : turn;

/** 질문 직전 화면의 스냅샷만 사용해요. 실행 주소·ID와 원 장부의 민감한 답 본문은 다시 보내지 않아요. */
export function conversationOf(turns: Turn[]): StaffConversation {
  const recent = turns.filter((turn) => turn.q.trim() && !turn.pending && !turn.error).slice(-3);
  const shownFields = (fields: ActionCard["after"]) => fields.slice(0, 8).map(({ key, text }) => ({ key: key.slice(0, 40), text: text.slice(0, 2000) }));
  const taskLabels: Record<Task, string> = { today: "오늘 일정", left: "남은 업무", notes: "알림장 준비", consult: "상담 준비" };
  const isWork = (turn: Turn) => turn.snapshot !== undefined || !!turn.tasks?.length;
  return {
    recent: recent.map((turn) => isWork(turn) ? {
      question: (turn.tasks ?? []).map((task) => taskLabels[task]).filter(Boolean).join(", ") || "업무 조회",
      answer: "",
    } : ({
      question: turn.q.slice(0, 2000),
      answer: turn.contextAnswer?.slice(0, 2000) ?? "",
      ...(turn.contextToken ? { context_token: turn.contextToken } : {}),
    })),
    pending_actions: recent.filter((turn) => !isWork(turn)).flatMap((turn) => (turn.actions ?? []).flatMap((card, i) => turn.results?.[i] ? [] : [{
      kind: card.kind, title: card.title.slice(0, 300), before: card.before ? shownFields(card.before) : null, after: shownFields(card.after),
    }])).slice(-3),
  };
}

/* 하루 순서대로. 행사 준비물은 안내 글에 있어 선생님 칩에서는 뺀다. 아이 이름은 넣지 않는다. */
const EXAMPLE_QUESTIONS: { text: string; fill?: string; teacherOnly?: boolean; directorOnly?: boolean }[] = [
  { text: "오늘 우리 반 투약·하원 요청은?" },
  { text: "관찰 기록 남겨 줘", fill: "관찰 기록 남겨 줘: ", teacherOnly: true },
  { text: "알림장 초안 확인해 줘", teacherOnly: true },
  { text: "상담 요청 확인해 줘", teacherOnly: true },
  { text: "이번 주 행사 준비물은?", directorOnly: true },
];
export function answerTurn(r: StaffAnswer) {
  const tasks = r.task_keys?.length ? r.task_keys : undefined;
  return { tasks, showCare: r.show_care_link === true, a: tasks ? (r.display_answer ?? "") : r.answer, contextAnswer: r.context_answer, contextToken: r.context_token,
    actions: r.actions, evidence: r.evidence, conflict: r.conflict, error: false };
}
const BACK = { back: { to: "/teacher/ask", label: "AI에게 묻기" } }; /* 글에서 뒤로 가면 이 대화로 돌아온다 */
const still = () => typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
const wait = (ms: number) => new Promise((r) => setTimeout(r, still() ? 0 : ms));

function useToday(tasks: Task[], turnId: number, consultLive = true) {
  const cls = useClassId();
  const { today } = thisWeek();
  const cards = useQuery({ enabled: consultLive && tasks.includes("consult"), queryKey: ["ask-cards", turnId], refetchOnMount: "always", refetchOnWindowFocus: false, refetchOnReconnect: false, queryFn: loadAskCards });
  const consults = useQuery({ enabled: consultLive && tasks.includes("consult"), queryKey: ["ask-consult-requests", turnId], refetchOnMount: "always", refetchOnWindowFocus: false, refetchOnReconnect: false, queryFn: loadConsultRequests });
  const notes = useQuery({ enabled: tasks.includes("notes"), queryKey: ["ask-notes", cls, today, turnId], queryFn: () => loadNotes(cls, today) });
  const cal = useQuery({ enabled: tasks.includes("today"), queryKey: ["ask-cal", today, turnId], queryFn: () => api<{ items: Cal[] }>(`/api/v1/calendar?from=${today}&to=${today}`).then((r) => r.items) });
  return { cards, consults, notes, cal };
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

const Dots = () => <div className="bub ans in" aria-label="온이 입력하고 있어요" role="status"><span className="dots"><i /><i /><i /></span></div>;

/** 온의 말 묶음. 얼굴은 맨 위에 한 번만 있다 */
const OnGroup = ({ children }: { children: React.ReactNode }) => <div className="col in" style={{ gap: 8, width: "100%", minWidth: 0, alignItems: "flex-start" }}>{children}</div>;

export default function AskV2() {
  const { user, role } = useSession();
  const call = role === "director" ? "원장님" : "선생님";
  /* 원장님은 반 화면(알림장·상담)이 없어서 원 일정과 묻는 말 예시만 둔다. 서버도 원장님께는 나머지 카드를 고르지 않는다 */
  const examples = EXAMPLE_QUESTIONS.filter((x) => (role === "director" ? !x.teacherOnly : !x.directorOnly));
  const [today, setToday] = useState(thisWeek().today);
  const storeKey = user?.id ? historyKey(user.id) : null;
  const scopeKey = user?.id ? `${user.id}:${[...(user.classroom_ids ?? [])].sort().join(",")}:${today}` : "-";
  const [turns, setTurns] = useState<Turn[]>(() => (storeKey ? readHistory(storeKey, today) : []));
  const [turnsScope, setTurnsScope] = useState(scopeKey);
  const [text, setText] = useState("");
  const [again, setAgain] = useState(false); /* 확인 카드에서 [고치기]를 누른 뒤, 다음 말을 보낼 때까지 */
  const seq = useRef(0);
  const body = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLFormElement>(null);
  const questionInput = useRef<HTMLInputElement>(null);
  const activeTurns = turnsScope === scopeKey ? turns : (storeKey ? readHistory(storeKey, today) : []);
  useEffect(() => {
    const syncDay = () => {
      const next = thisWeek().today;
      setToday((prev) => (prev === next ? prev : next));
    };
    window.addEventListener("focus", syncDay);
    if (typeof document !== "undefined") document.addEventListener("visibilitychange", syncDay);
    return () => {
      window.removeEventListener("focus", syncDay);
      if (typeof document !== "undefined") document.removeEventListener("visibilitychange", syncDay);
    };
  }, []);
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
  const atKey = storeKey ? `${storeKey}.at` : null;
  const [saved] = useState(() => { try { return atKey ? JSON.parse(sessionStorage.getItem(atKey) ?? "null") as { id: string; top: number } | null : null; } catch { return null; } });
  const seen = useRef(saved);
  const lastId = activeTurns.at(-1)?.id; /* 대화는 20개까지만 남아 개수로는 새 질문을 알 수 없다 */
  const asked = useRef(lastId);
  /* 화면이 스스로 자리를 잡는 방식(12/30 성주: 긴 답은 첫 줄부터).
     answer = 마지막 답에 맞춘다. 다 들어가면 맨 아래, 길면 첫 줄 / end = 손으로 맨 아래에 갔으니 거기 머문다 / null = 읽는 중이라 그대로 둔다 */
  const follow = useRef<"answer" | "end" | null>("answer");
  const placed = useRef(-1);
  const toSeen = () => {
    const el = seen.current && body.current?.querySelector(`[data-turn="${seen.current.id}"]`);
    if (!el || !seen.current) return false;
    const main = el.closest(".main") as HTMLElement | null;
    const scroller = main && main.scrollHeight > main.clientHeight + 1 && getComputedStyle(main).overflowY !== "visible" ? main : document.scrollingElement;
    if (scroller) {
      scroller.scrollTop += el.getBoundingClientRect().top - seen.current.top;
      follow.current = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 2 ? "end" : null;
    }
    return true;
  };
  useEffect(() => {
    if (atKey) try { sessionStorage.removeItem(atKey); } catch { /* 저장소를 못 쓰면 맨 아래를 보인다 */ }
    const stop = () => { seen.current = null; };
    const on = ["wheel", "touchstart", "keydown", "pointerdown"] as const;
    on.forEach((e) => window.addEventListener(e, stop, { passive: true }));
    return () => on.forEach((e) => window.removeEventListener(e, stop));
  }, [atKey]);
  const keep = (e: React.MouseEvent) => {
    if (!atKey) return;
    const turn = (e.target as HTMLElement).closest("a") && (e.target as HTMLElement).closest<HTMLElement>("[data-turn]");
    if (turn) try { sessionStorage.setItem(atKey, JSON.stringify({ id: turn.dataset.turn, top: turn.getBoundingClientRect().top })); } catch { /* 저장을 못 하면 맨 아래로 돌아온다 */ }
  };
  /* 답이 나오거나 카드가 늦게 와도 같은 기준으로 다시 맞춘다 */
  const place = () => {
    const sc = body.current?.closest<HTMLElement>(".main");
    if (!sc || toSeen() || !follow.current) return;
    const turn = [...sc.querySelectorAll<HTMLElement>("[data-turn]")].at(-1);
    const first = turn?.querySelector(":scope > .bub.me")?.nextElementSibling ?? turn;
    const bottom = sc.scrollHeight - sc.clientHeight;
    const start = first ? sc.scrollTop + first.getBoundingClientRect().top - sc.getBoundingClientRect().top - 8 : bottom;
    sc.scrollTop = follow.current === "end" ? bottom : Math.min(bottom, start);
    placed.current = sc.scrollTop;
  };
  useEffect(() => {
    const el = body.current;
    const sc = el?.closest<HTMLElement>(".main");
    if (!el || !sc) return;
    const read = () => {
      if (Math.abs(sc.scrollTop - placed.current) < 2) return; /* 화면이 스스로 옮긴 것 */
      const low = sc.scrollHeight - sc.scrollTop - sc.clientHeight < 40;
      follow.current = !low ? null : sc.querySelector("[data-turn]:last-child .dots") ? "answer" : "end";
      placed.current = -1;
    };
    const ro = new ResizeObserver(place);
    ro.observe(el);
    sc.addEventListener("scroll", read, { passive: true });
    return () => { ro.disconnect(); sc.removeEventListener("scroll", read); };
  }, []);
  useEffect(() => {
    if (lastId === undefined) return;
    if (asked.current !== lastId) seen.current = null; /* 새로 물으면 새 질문과 답을 보인다 */
    asked.current = lastId;
    const frame = requestAnimationFrame(() => { if (!seen.current) follow.current = "answer"; place(); });
    return () => cancelAnimationFrame(frame);
  }, [lastId]);
  useEffect(() => {
    if (turnsScope !== scopeKey) {
      const fresh = storeKey ? readHistory(storeKey, today) : [];
      setTurnsScope(scopeKey);
      setTurns(fresh);
      setText("");
      setAgain(false);
      seen.current = null;
      seq.current = fresh.reduce((m, t) => Math.max(m, t.id), 0);
      asked.current = fresh.at(-1)?.id;
      return;
    }
    if (!storeKey) return;
    seq.current = Math.max(seq.current, ...turns.map((turn) => turn.id));
    try {
      const saved = turns.map((turn) => {
        const dated = { ...turn, day: turn.day ?? today };
        return dated.pending ? { ...dated, pending: false, error: true, a: "답을 받지 못했어요. 다시 시도해 주세요." } : settled(dated);
      }).slice(-20);
      if (saved.length) sessionStorage.setItem(storeKey, JSON.stringify(saved));
      else sessionStorage.removeItem(storeKey);
    } catch {
      // 저장을 못 해도 현재 대화는 계속 볼 수 있다.
    }
  }, [scopeKey, storeKey, today, turns, turnsScope]);
  const busy = activeTurns.some((t) => t.pending);
  const addTurn = (turn: Turn) => setTurns((v) => [...v, { ...turn, day: turn.day ?? today }].slice(-20));
  const nextId = () => { seq.current = Math.max(seq.current, ...activeTurns.map((turn) => turn.id)); return ++seq.current; };
  const ask = async (q: string) => {
    const t = q.trim();
    if (!t || busy) return;
    setText("");
    setAgain(false);
    const id = nextId();
    const context = conversationOf(activeTurns);
    addTurn({ id, q: t, pending: true });
    const put = (x: Partial<Turn>) => setTurns((v) => v.map((o) => (o.id === id ? { ...o, ...x, pending: false } : o)));
    await fetchAnswer({ question: t, ...context }, put);
  };
  /* 답까지 20초를 넘길 때가 있어 90초를 기다린다(api/staff.ts) */
  const staffAsk = useStaffAsk();
  const fetchAnswer = async (input: StaffQuestion, put: (result: Partial<Turn>) => void) => {
    try {
      const [r] = await Promise.all([staffAsk.mutateAsync(input), wait(700)]);
      put(answerTurn(r));
    } catch {
      put({ a: "답을 가져오지 못했어요.", error: true });
    }
  };
  const retry = (id: number) => {
    const turn = activeTurns.find((item) => item.id === id);
    if (!turn || busy) return;
    setTurns((v) => v.map((item) => item.id === id ? { ...item, a: undefined, evidence: undefined, pending: true, error: false } : item));
    const context = conversationOf(activeTurns.slice(0, activeTurns.indexOf(turn)));
    void fetchAnswer({ question: turn.q, ...context }, (result) => setTurns((v) => v.map((item) => item.id === id ? { ...item, ...result, pending: false } : item)));
  };
  return (
    <>
      {activeTurns.length > 0
        ? <header className="askhd ask"><OnFace size={44} mood={busy ? "think" : "idle"} /><h1>AI에게 묻기</h1><button type="button" aria-label="대화 지우기" disabled={busy} onClick={() => setTurns([])}>지우기</button></header>
        : <header className="hd"><div className="f1"><h1>AI에게 묻기</h1></div></header>}
      <main className="main ask" style={{ gap: 14, paddingBottom: 170 }}>
        <div ref={body} className="col" style={{ gap: 14 }} onClickCapture={keep}>
          {activeTurns.length === 0 && <section aria-label="AI 질문 안내" style={{ display: "flex", flexDirection: "column", gap: 12, padding: "4px 2px 0" }}>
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
          </section>}
          {activeTurns.map((t) => (
            <div key={t.id} data-turn={t.id} className="col" style={{ gap: 10 }}>
              {t.log ? <OnGroup><div className="bub ans in">{t.log}</div></OnGroup> : <>
                <div className="bub me in">{t.q}</div>
                {t.tasks && <TaskReply turnId={t.id} tasks={t.tasks} snapshot={t.snapshot} onSnapshot={(snap) => setTurns((v) => v.map((o) => (o.id === t.id && !o.snapshot ? { ...o, snapshot: snap } : o)))} />}
                {!!(!t.tasks || t.a || t.showCare || t.actions?.length || t.evidence?.length) && <Answer turn={t} onRetry={retry} onResult={(i, r) => setTurns((v) => v.map((o) => o.id === t.id ? { ...o, results: { ...o.results, [i]: r } } : o))} onOther={() => { setText(t.q); setAgain(true); requestAnimationFrame(() => questionInput.current?.focus()); }} />}
              </>}
            </div>
          ))}
        </div>
      </main>
      <form ref={composer} className="bbar ask ask-composer" style={{ display: "flex", flexDirection: "column", gap: 8 }} onSubmit={(e) => { e.preventDefault(); if (!busy) ask(text); }}>
        {activeTurns.length === 0 && <>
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

/** 묻는 말의 답: 기다리는 동안 점점점 → 답과 근거, 단추를 한 번에 */
function Answer({ turn, onRetry, onResult, onOther }: { turn: Turn; onRetry: (id: number) => void; onResult: (index: number, r: ActionResult) => void; onOther: () => void }) {
  const base = useSession().role === "director" ? "/director" : "/teacher";
  if (turn.pending || turn.a === undefined) return <OnGroup><Dots /></OnGroup>;
  return (
    <OnGroup>
      {turn.conflict && <span className="chip ai in">자료끼리 내용이 달라요</span>}
      {turn.a && <div className="bub ans in" style={{ whiteSpace: "pre-line" }}>{turn.a}</div>}
      {turn.evidence && turn.evidence.length > 0 && <div className="in"><EvidenceChips items={turn.evidence} /></div>}
      {turn.actions && turn.actions.length > 0 && <ActionCards cards={turn.actions} results={turn.results} onResult={onResult} onOther={onOther} />}
      {turn.showCare && <Link to={`${base}/care`} className="pill chipb in">오늘 케어 열기</Link>}
      {turn.error && <button type="button" className="pill chipb in" onClick={() => onRetry(turn.id)}>다시 시도</button>}
    </OnGroup>
  );
}

type Row = { id: string; child: string; title: string; line: string; to: string; consultSlots?: boolean; track?: "card" | "followup" | "consult_wait"; waitingState?: WaitingState; waitingCardId?: string | null };
/** say = 답 한 문장. 카드에는 여는 줄(rows)이나 값(facts)만 두고, 단추는 처리하는 화면으로 간다. title이 없으면 카드 없이 갈 곳만 */
type Result = { key: string; say: string; title?: string; head?: boolean; go?: string; to: string; rows?: Row[]; facts?: [string, string][]; lines?: string[] };

type ConsultCard = {
  card: { version: number; status: string; kind: string; my_turn?: boolean; assignee?: { id?: string; display_name?: string; role?: string } | null };
  request: { id?: string; status?: string } | null;
  parent_choices: { slot_id: number; period: { start: string; end: string }; room: string }[];
  requested_mode?: "in_person" | "video" | null;
  director_instruction?: { text: string } | null;
};
type HttpErr = { status?: number; code?: string; message?: string; details?: { director_instruction?: boolean } };
const asHttpErr = (e: unknown): HttpErr => (e && typeof e === "object" ? (e as HttpErr) : {});
const formatSlot = (p: { start: string; end: string }) => {
  const a = new Date(p.start);
  const b = new Date(p.end);
  const day = a.toLocaleDateString("ko-KR", { timeZone: "Asia/Seoul", month: "long", day: "numeric", weekday: "short" });
  const t = (d: Date) => d.toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false });
  return `${day} ${t(a)} ~ ${t(b)}`;
};

async function readAllPages<T extends { id: string }>(url: string, signal?: AbortSignal, restart = true): Promise<T[]> {
  const rows = new Map<string, T>();
  let total: number | undefined;
  let size: number | undefined;
  for (let page = 1; page <= 100; page++) {
    const data = await api<{ items: T[]; total: number; page: number; size: number }>(`${url}page=${page}&size=100`, { signal });
    if (total !== undefined && total !== data.total) {
      if (restart) return readAllPages<T>(url, signal, false);
      break;
    }
    total = data.total;
    size ??= data.size;
    if (data.page !== page || data.size !== size || !Number.isSafeInteger(size) || size <= 0 || size > 100
      || !Number.isSafeInteger(total) || total < 0 || total > size * 100
      || data.items.length !== Math.min(size, total - rows.size)) break;
    for (const item of data.items) rows.set(item.id, item);
    if (rows.size !== Math.min(page * size, total)) break;
    if (rows.size === total) return [...rows.values()];
  }
  const err = new Error("목록이 바뀌었어요. 다시 불러와 주세요.") as Error & { status: number };
  err.status = 409;
  throw err;
}

function ConsultRow({ row, turnId }: { row: Row; turnId: number }) {
  const { id, to } = row;
  const qc = ReactQuery.useQueryClient?.();
  const { user } = useSession();
  const detail = useQuery({ queryKey: ["v2-card", id], queryFn: () => api<ConsultCard>(`/api/v1/cards/${id}`), refetchOnMount: "always" });
  const d = detail.data;
  const hasChoices = !!d?.parent_choices.length;
  const mine = useQuery({
    queryKey: ["cards", "detail", id, "assignee", user?.org_id, user?.id, d?.card.version],
    enabled: hasChoices && user?.role === "teacher",
    gcTime: 0,
    staleTime: 0,
    retry: false,
    queryFn: async ({ signal }) => {
      if (!user?.id) return null;
      const cards = await readAllPages<{ id: string; kind: string; version: number; assignee?: { id: string } | null; parent_choice_count?: number | null }>("/api/v1/cards?assignee=me&kind=consult_slots&", signal);
      const found = cards.find((c) => c.id === id && c.kind === "consult_slots" && c.assignee?.id === user.id);
      if (found && d?.card.version !== undefined && found.version !== d.card.version) {
        const err = new Error("카드가 바뀌었어요.") as Error & { status: number };
        err.status = 409;
        throw err;
      }
      return found?.parent_choice_count ?? null;
    },
  });
  const reviews = useQuery({
    queryKey: ["cards", "detail", id, "staff", "reviews", user?.org_id, user?.id],
    enabled: hasChoices,
    gcTime: 0,
    staleTime: 0,
    retry: false,
    queryFn: ({ signal }) => readAllPages<{ id: string; target: { card_id: string | null } }>("/api/v1/staff/reviews?", signal),
  });
  const review = reviews.data?.find((r) => r.target.card_id === id);
  const [chosen, setChosen] = useState<number>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [lastErrCode, setLastErrCode] = useState<string>();
  const [done, setDone] = useState(false);
  const [bookedPeriod, setBookedPeriod] = useState<{ start: string; end: string } | null>(null);
  const lock = useRef(false);

  const choices = d?.parent_choices ?? [];
  const picked = choices.some((c) => c.slot_id === chosen) ? chosen : choices[0]?.slot_id;
  const closed = !!d && (["done", "rejected"].includes(d.card.status) || ["sent_or_booked", "completed", "rejected"].includes(d.request?.status ?? ""));
  const dropped = !!d && (d.card.status === "rejected" || d.request?.status === "rejected");
  const bookedAlready = !!d && !dropped && (d.card.status === "done" || ["sent_or_booked", "completed"].includes(d.request?.status ?? ""));
  const held = !!d && d.request?.status === "escalated";
  const paused = !!d && d.card.status === "on_hold";
  const notMine = !!d && (d.card.my_turn === false || d.card.assignee?.role === "director" || user?.role !== "teacher" || mine.data === null);
  const checking = (user?.role === "teacher" && mine.isFetching) || reviews.isFetching;
  const checkFailed = (user?.role === "teacher" && mine.isError) || reviews.isError;
  const choicesMatch = typeof mine.data === "number" && mine.data > 0 && mine.data === choices.length;
  const canBook = !!d && choices.length > 0 && !done && !closed && !held && !paused && !notMine
    && d.card.kind === "consult_slots" && d.card.status === "pending" && d.request?.status === "awaiting_review"
    && choicesMatch && !checking && !checkFailed && !review;
  const consultTo = d?.request?.id ? `/teacher/consults/${d.request.id}` : to;
  const reproposed = !!d && d.request?.status === "needs_info" && lastErrCode === "SLOT_TAKEN";

  const book = async () => {
    if (!canBook || picked === undefined || lock.current || busy || !d) return;
    lock.current = true;
    setBusy(true);
    setError("");
    setLastErrCode(undefined);
    const chosenSlot = choices.find((c) => c.slot_id === picked);
    try {
      await api(`/api/v1/cards/${id}/bookings`, { method: "POST", body: JSON.stringify({ version: d.card.version, slot_id: picked }) });
      setBookedPeriod(chosenSlot?.period ?? null);
      setDone(true);
      /* 현재 턴의 확정 완료 안내가 바로 사라지지 않게 ask-cards는 즉시 무효화하지 않는다 */
      void qc?.invalidateQueries({ queryKey: ["v2-inbox"] });
      void qc?.invalidateQueries({ queryKey: ["v2-card", id] });
      void qc?.invalidateQueries({ queryKey: ["cards"] });
      void qc?.invalidateQueries({ queryKey: ["request"] });
      void qc?.invalidateQueries({ queryKey: ["consult-requests"] });
      void qc?.invalidateQueries({ queryKey: ["v2-home-cards"] });
      void qc?.invalidateQueries({ queryKey: ["staff", "reviews"] });
    } catch (e) {
      const err = asHttpErr(e);
      setLastErrCode(err.code);
      if (err.status === 409) {
        if (err.details?.director_instruction) setError(err.message || "원장님 지시를 먼저 확인해 주세요.");
        else if (err.code === "CARD_VERSION_CONFLICT") setError("그사이 글이 바뀌어서 최신 상태를 불러왔어요.");
        else if (err.code === "ALREADY_DECIDED" || err.message === "이미 결정한 카드예요.") setError("다른 분이 먼저 정했어요.");
        else setError(err.message || "시간을 확정하지 못했어요. 최신 상태를 확인해 주세요.");
        void detail.refetch();
        void mine.refetch();
        void reviews.refetch();
      } else if (err.status === 403) {
        setError(err.message || "담당 선생님만 시간을 확정할 수 있어요.");
        void detail.refetch();
        void mine.refetch();
      } else {
        setError(err.status && err.status < 500 && err.message ? err.message : "시간을 확정하지 못했어요. 다시 확인해 주세요.");
      }
    } finally {
      lock.current = false;
      setBusy(false);
    }
  };

  const rowLine = done ? "상담 시간을 확정했어요"
    : bookedAlready ? "이미 확정된 상담이에요"
    : dropped ? "진행하지 않는 상담이에요"
    : reproposed ? "다른 시간을 다시 제안했어요"
    : row.line;
  const rowTo = done || bookedAlready ? consultTo : to;
  const lineStyle = done || bookedAlready ? { fontSize: 14, lineHeight: 1.45 } : { fontSize: 14, color: "var(--ink2)", lineHeight: 1.45 };
  const head = (
    <Link to={rowTo} state={BACK} className="li" style={{ minHeight: 56, gap: 10, padding: "8px 0" }}>
      <span className="f1" style={{ minWidth: 0 }}>
        <b style={{ display: "block", fontSize: 15, fontWeight: 700, overflowWrap: "anywhere" }}>{row.title}</b>
        <span className={done || bookedAlready ? "s-ok" : undefined} style={lineStyle}>{rowLine}</span>
      </span>
      <span className="chev"><Chev /></span>
    </Link>
  );

  if (detail.isError) return <>{head}<p role="alert" className="fn" style={{ margin: "0 0 8px" }}>시간을 불러오지 못했어요. <button type="button" className="pill chipb" onClick={() => void detail.refetch()}>다시 불러오기</button></p></>;
  if (!d) return <>{head}<p className="fn" style={{ margin: "0 0 8px" }}>보호자가 고른 시간을 불러오고 있어요.</p></>;
  const note = d.director_instruction?.text ? <p className="fn" style={{ margin: 0, whiteSpace: "pre-wrap" }}><b>원장님 지시</b> · {d.director_instruction.text}</p> : null;
  if (done) return <>{head}<div className="col" style={{ gap: 8, padding: "4px 0 12px" }}>
    <p role="status" className="fn" style={{ margin: 0 }}>{bookedPeriod ? `${formatSlot(bookedPeriod)}으로 확정했어요.` : "상담 시간을 확정했어요."}</p>
    <Link to={consultTo} state={BACK} className="btn gray">상담 보기</Link>
  </div></>;
  if (!choices.length || bookedAlready || dropped) {
    const statusMsg = bookedAlready ? "이미 상담 시간이 확정된 글이에요."
      : dropped ? "진행하지 않는 상담이에요."
      : reproposed ? "보호자에게 다른 상담 시간을 다시 제안했어요. 보호자가 새 시간을 고르면 다시 확정할 수 있어요."
      : held ? "원장님 지시를 기다리고 있어요."
      : paused ? "보류해 둔 상담이에요."
      : notMine ? "담당 선생님만 시간을 확정할 수 있어요."
      : "아직 보호자가 고른 시간이 없어요.";
    return <>{head}<div className="col" style={{ gap: 8, padding: "4px 0 12px" }}>
      {note}
      {error && <p role="alert" className="fn" style={{ margin: 0 }}>{error}</p>}
      <p className="fn" style={{ margin: 0 }}>{statusMsg}</p>
      <Link to={bookedAlready ? consultTo : to} state={BACK} className={bookedAlready ? "btn gray" : "btn sm gray"} style={bookedAlready ? undefined : { alignSelf: "flex-start" }}>{bookedAlready ? "상담 보기" : "글 보기"}</Link>
    </div></>;
  }
  const blockedReason = review ? "시간을 확정하기 전에 확인할 일이 있어요."
    : held ? "원장님 지시를 기다리고 있어요."
    : paused ? "보류해 둔 상담이에요. 보류가 끝나면 확정할 수 있어요."
    : notMine ? "담당 선생님만 시간을 확정할 수 있어요."
    : reproposed ? "보호자에게 다른 상담 시간을 다시 제안했어요. 상태를 확인해 주세요."
    : null;
  const reloadChecks = () => { void detail.refetch(); void mine.refetch(); void reviews.refetch(); };
  return <>{head}<div className="col" style={{ gap: 10, padding: "8px 0 12px" }}>
    {note}
    <div role="radiogroup" aria-label="보호자가 고른 상담 시간" className="col" style={{ gap: 8 }}>
      {choices.map((c) => <label key={c.slot_id} className="row" style={{ gap: 10, alignItems: "center", minHeight: 44 }}>
        <input type="radio" name={`ask-slot-${turnId}-${id}`} checked={picked === c.slot_id} onChange={() => setChosen(c.slot_id)} disabled={!canBook && !checking} style={{ width: 20, height: 20, accentColor: "var(--blue)" }} />
        <span className="f1" style={{ fontSize: 14 }}><b>{formatSlot(c.period)}</b><span className="fn" style={{ display: "block" }}>{d.requested_mode === "video" ? "화상 상담" : c.room ? `${c.room} · 대면 상담` : "대면 상담"}</span></span>
      </label>)}
    </div>
    {canBook ? (
      <button type="button" className="btn pri" disabled={busy} onClick={() => void book()}>{busy ? "확정 중이에요" : "이 시간으로 확정"}</button>
    ) : blockedReason ? (
      <div className="col" style={{ gap: 8 }}>
        <p className="fn" style={{ margin: 0 }}>{blockedReason}</p>
        <Link to={to} state={BACK} className="btn sm gray" style={{ alignSelf: "flex-start" }}>글에서 확인</Link>
      </div>
    ) : checking ? (
      <button type="button" className="btn pri" disabled>상태를 확인하고 있어요</button>
    ) : checkFailed ? (
      <div className="col" style={{ gap: 8 }}>
        <p role="alert" className="fn" style={{ margin: 0 }}>현재 상태를 확인하지 못했어요.</p>
        <div className="row" style={{ gap: 8 }}>
          <button type="button" className="pill chipb" onClick={reloadChecks}>다시 불러오기</button>
          <Link to={to} state={BACK} className="btn sm gray">글에서 확인</Link>
        </div>
      </div>
    ) : (
      <div className="col" style={{ gap: 8 }}>
        <p className="fn" style={{ margin: 0 }}>보호자 선택 상태가 바뀌었어요. 다시 불러와 확인해 주세요.</p>
        <div className="row" style={{ gap: 8 }}>
          <button type="button" className="pill chipb" onClick={reloadChecks}>다시 불러오기</button>
          <Link to={to} state={BACK} className="btn sm gray">글에서 확인</Link>
        </div>
      </div>
    )}
    {error && <p role="alert" className="fn" style={{ margin: 0 }}>{error}</p>}
  </div></>;
}

/** 저장된 대화(스냅샷) 안의 일반 상담 카드 줄: 대화 문구는 유지하되, 이 글이 끝났는지는 현재 카드 상태로 보여 준다. */
function LiveCardRow({ row, live }: { row: Row; live: boolean }) {
  const detail = useQuery({
    queryKey: ["v2-card", row.id],
    queryFn: () => api<ConsultCard>(`/api/v1/cards/${row.id}`),
    enabled: live,
    refetchOnMount: "always",
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const d = live ? detail.data : undefined;
  const cardClosed = !!d && (d.card.status === "done" || d.card.status === "rejected");
  const dropped = !!d && (d.card.status === "rejected" || d.request?.status === "rejected");
  const booked = !!d && cardClosed && !dropped && d.card.kind === "consult_slots" && d.request?.status === "sent_or_booked";
  const done = !!d && cardClosed && !dropped && !booked;
  const directorTurn = !!d && !cardClosed && !dropped && (d.request?.status === "escalated" || (d.card.my_turn === false && d.card.assignee?.role === "director"));
  const otherTurn = !!d && !cardClosed && !dropped && !directorTurn && d.card.my_turn === false;
  const onHold = !!d && !cardClosed && !dropped && !directorTurn && !otherTurn && d.card.status === "on_hold";
  const line = booked ? "이미 확정된 상담이에요"
    : done ? "처리를 마친 글이에요"
    : dropped ? "진행하지 않는 상담이에요"
    : directorTurn ? "원장님이 확인하는 중"
    : otherTurn ? "다른 선생님이 확인하는 중"
    : onHold ? "보류해 둔 상담"
    : row.line;
  const to = booked && d?.request?.id ? `/teacher/consults/${d.request.id}` : row.to;
  const ok = booked || done;
  return (
    <Link to={to} state={BACK} className="li" style={{ minHeight: 56, gap: 10, padding: "8px 0" }}>
      <span className="f1" style={{ minWidth: 0 }}>
        <b style={{ display: "block", fontSize: 15, fontWeight: 700, overflowWrap: "anywhere" }}>{row.title}</b>
        <span className={ok ? "s-ok" : undefined} style={ok ? { fontSize: 14, lineHeight: 1.45 } : { fontSize: 14, color: "var(--ink2)", lineHeight: 1.45 }}>{line}</span>
      </span>
      <span className="chev"><Chev /></span>
    </Link>
  );
}

const PARENT_WAIT_STATES = new Set<WaitingState>(["choosing_slots", "waiting_parent", "preparing_slots"]);

function LiveWaitRowView({ row, st, assigneeRole, cd }: { row: Row; st?: string; assigneeRole?: string | null; cd?: ConsultCard }) {
  const wasParentWait = !!row.waitingState && PARENT_WAIT_STATES.has(row.waitingState);
  const cardOtherTeacher = !!cd && cd.card.my_turn === false && cd.card.assignee?.role !== "director";
  const cardDirector = !!cd && ((cd.card.my_turn === false && cd.card.assignee?.role === "director") || cd.request?.status === "escalated");
  const cardUnassigned = !!cd && !cd.card.assignee;
  const cardOnHold = !!cd && cd.card.status === "on_hold" && !cardOtherTeacher && !cardDirector && !cardUnassigned;
  const cardPendingMine = !!cd && cd.card.status === "pending" && !cardOtherTeacher && !cardDirector && !cardUnassigned;
  let line = row.line;
  let to = row.to;
  if (st === "sent_or_booked") {
    line = "이미 확정된 상담이에요";
    to = `/teacher/consults/${row.id}`;
  } else if (st === "completed") {
    line = "끝난 상담이에요";
    to = `/teacher/consults/${row.id}`;
  } else if (st === "rejected") {
    line = "진행하지 않는 상담이에요";
    to = `/teacher/consults/${row.id}`;
  } else if (st === "escalated") {
    line = "원장님이 확인하는 중";
    to = `/teacher/consults/${row.id}`;
  } else if (st === "awaiting_review") {
    if (cd) {
      if (cardUnassigned) line = "담당 선생님을 정하는 중";
      else if (cardDirector) line = "원장님이 확인하는 중";
      else if (cardOtherTeacher) line = "다른 선생님이 확인하는 중";
      else if (cardOnHold) line = row.waitingState === "on_hold" ? row.line : "보류해 둔 상담";
      else if (cardPendingMine) {
        line = cd.card.kind === "consult_slots" && (cd.parent_choices?.length > 0 || row.waitingState === "choosing_slots" || row.waitingState === "preparing_slots")
          ? "보호자가 시간을 골랐어요 · 확인해 주세요"
          : "보호자 답이 왔어요 · 확인해 주세요";
        if (row.waitingCardId) to = `/teacher/inbox/${row.waitingCardId}`;
      }
    } else if (wasParentWait) {
      if (assigneeRole === "director") {
        line = "원장님이 확인하는 중";
      } else {
        line = row.waitingState === "waiting_parent"
          ? "보호자 답이 왔어요 · 확인해 주세요"
          : "보호자가 시간을 골랐어요 · 확인해 주세요";
        if (row.waitingCardId) to = `/teacher/inbox/${row.waitingCardId}`;
      }
    }
  } else if (st === "on_hold" && cd) {
    if (cardUnassigned) line = "담당 선생님을 정하는 중";
    else if (cardDirector) line = "원장님이 확인하는 중";
    else if (cardOtherTeacher) line = "다른 선생님이 확인하는 중";
    else if (row.waitingState !== "on_hold") line = "보류해 둔 상담";
  }
  const ok = st === "sent_or_booked" || st === "completed";
  return (
    <Link to={to} state={BACK} className="li" style={{ minHeight: 56, gap: 10, padding: "8px 0" }}>
      <span className="f1" style={{ minWidth: 0 }}>
        <b style={{ display: "block", fontSize: 15, fontWeight: 700, overflowWrap: "anywhere" }}>{row.title}</b>
        <span className={ok ? "s-ok" : undefined} style={ok ? { fontSize: 14, lineHeight: 1.45 } : { fontSize: 14, color: "var(--ink2)", lineHeight: 1.45 }}>{line}</span>
      </span>
      <span className="chev"><Chev /></span>
    </Link>
  );
}

function LiveWaitRowWithCard({ row, cardId, st, assigneeRole }: { row: Row; cardId: string; st?: string; assigneeRole?: string | null }) {
  const cardDetail = useQuery({
    queryKey: ["v2-card", cardId],
    queryFn: () => api<ConsultCard>(`/api/v1/cards/${cardId}`),
    retry: false,
    refetchOnMount: "always",
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  return <LiveWaitRowView row={row} st={st} assigneeRole={assigneeRole} cd={cardDetail.data} />;
}

/** 저장된 대화 안의 '기다리는 중인 상담' 줄: 요청과 카드의 지금 사실만 반영하고, 남이 맡은 일을 내 일처럼 바꾸지 않는다. */
function LiveWaitRow({ row, live }: { row: Row; live: boolean }) {
  const detail = useQuery({
    queryKey: ["request", row.id],
    queryFn: () => api<{ request?: { id?: string; status?: string; assignee_role?: string | null } }>(`/api/v1/requests/${row.id}`),
    enabled: live,
    refetchOnMount: "always",
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const st = live ? detail.data?.request?.status : undefined;
  const assigneeRole = live ? detail.data?.request?.assignee_role : undefined;
  if (live && row.waitingCardId && (st === "awaiting_review" || st === "on_hold")) {
    return <LiveWaitRowWithCard row={row} cardId={row.waitingCardId} st={st} assigneeRole={assigneeRole} />;
  }
  return <LiveWaitRowView row={row} st={st} assigneeRole={assigneeRole} />;
}

/** 저장된 대화 안의 섞인 부탁 줄: 검토 목록에서 이미 사라졌으면 완료 상태로 보여 준다. */
function FollowupRow({ row, finished }: { row: Row; finished: boolean }) {
  return (
    <Link to={row.to} state={BACK} className="li" style={{ minHeight: 56, gap: 10, padding: "8px 0" }}>
      <span className="f1" style={{ minWidth: 0 }}>
        <b style={{ display: "block", fontSize: 15, fontWeight: 700, overflowWrap: "anywhere" }}>{row.title}</b>
        <span className={finished ? "s-ok" : undefined} style={finished ? { fontSize: 14, lineHeight: 1.45 } : { fontSize: 14, color: "var(--ink2)", lineHeight: 1.45 }}>
          {finished ? "처리를 마친 글이에요" : row.line}
        </span>
      </span>
      <span className="chev"><Chev /></span>
    </Link>
  );
}

/**
 * 맡긴 일 답.
 * 상담('consult')은 '그때 한 말'(말풍선·목록 스냅샷)을 첫 조회 시점에 턴에 고정하고,
 * 각 줄의 확정·완료·담당 여부는 줄별 실시간 상태로 보여 준다.
 * 오늘 일정('today')과 오늘 알림장 초안('notes')은 스냅샷으로 고정하지 않고 현재 오늘 상태를 보여 준다.
 */
function TaskReply({ turnId, tasks, snapshot, onSnapshot }: { turnId: number; tasks: Task[]; snapshot?: Result[]; onSnapshot?: (results: Result[]) => void }) {
  const director = useSession().role === "director";
  const hasConsult = tasks.includes("consult");
  const consultSnap = hasConsult ? snapshot?.filter((r) => r.key === "consult" || r.key === "consult-wait") : undefined;
  const frozen = !!consultSnap?.length;
  const { cards, consults, notes, cal } = useToday(tasks, turnId, !frozen);
  const hasSnapshotFollowups = !!consultSnap?.some((r) => r.rows?.some((x) => x.track === "followup"));
  const mixed = useFollowups((!frozen && hasConsult) || hasSnapshotFollowups);
  const kids = useKids(tasks.includes("notes"));
  const consultReady = !hasConsult || frozen || (cards.isSuccess && !cards.isFetching && consults.isSuccess && !consults.isFetching && !mixed.loading);
  const consultFailed = hasConsult && !frozen && (cards.isError || consults.isError || mixed.failed);
  const otherReady = !((tasks.includes("notes") && (notes.isFetching || kids.isFetching || notes.isPending)) || (tasks.includes("today") && (cal.isFetching || cal.isPending)));
  const otherFailed = (tasks.includes("notes") && (notes.isError || kids.isError)) || (tasks.includes("today") && cal.isError);
  const ready = consultReady && otherReady;
  const failed = consultFailed || otherFailed;
  const possessive = (name: string) => {
    const last = name.charCodeAt(name.length - 1) - 0xac00;
    const hasFinal = last >= 0 && last <= 11171 && last % 28 !== 0;
    return `${name}${hasFinal ? "이" : ""}의`;
  };
  const make = (t: Task): Result[] => {
    if (t === "today") {
      const items = cal.data ?? [];
      const odd = items.filter((e) => e.conflict).length;
      const to = `${director ? "/director" : "/teacher"}/calendar?date=${thisWeek().today}`;
      if (!items.length) return [{ key: t, say: "오늘 잡힌 원 일정은 없어요.", go: "일정 열기", to }];
      return [{ key: t, say: `오늘 원 일정은 ${items.length}개예요.${odd ? ` 날짜가 다른 자료가 ${odd}개 있어요.` : ""}`, title: "오늘 일정", lines: items.slice(0, 3).map((e) => e.title), go: "일정 열기", to }];
    }
    /* 서버가 아직 '남은 업무'로 답할 때가 있다. 여기에는 할 일을 두지 않고 받은함으로 보낸다(12/28) */
    if (t === "left") return [{ key: t, say: "보호자 글은 받은함에서 확인해 주세요.", go: "받은함 열기", to: "/teacher/inbox" }];
    if (t === "notes") {
      const all = notes.data ?? [];
      if (!all.length) return [{ key: t, say: "오늘 알림장 초안이 아직 없어요.", go: "알림장 열기", to: "/teacher/notes" }];
      const needs = all.filter((n) => n.status === "needs_check" && n.open_checks.length > 0);
      const sent = all.filter((n) => n.status === "sent").length;
      if (sent === all.length) return [{ key: t, say: `오늘 알림장은 ${sent}명 모두 보냈어요.`, title: "오늘 알림장", facts: [["보낸 알림장", `${sent}명`]], go: "보낸 알림장 보기", to: "/teacher/notes/sent" }];
      const names = needs.map((note) => kids.data?.find((kid) => kid.id === note.child_id)?.display_name).filter((name): name is string => !!name);
      const say = !needs.length ? "초안을 모아 봤어요. 따로 확인을 부탁한 초안은 없어요."
        : names.length === needs.length ? `${names.slice(0, 2).map(possessive).join(", ")}${names.length > 2 ? ` 외 ${names.length - 2}명` : ""} 초안은 확인이 필요해요.`
          : `${needs.length}명 초안은 확인이 필요해요.`;
      /* 기록이 없는 아이 수는 서버가 주지 않아 적지 않는다 */
      return [{ key: t, say, title: "오늘 알림장", facts: [["확인할 초안", `${needs.length}명`], sent ? ["보낸 알림장", `${sent}명`] : ["그 밖의 초안", `${all.length - needs.length}명`]], go: "알림장 열기", to: "/teacher/notes/check" }];
    }
    /* 상담 글과, 다른 글에 섞인 상담 부탁, 그리고 기다리는 중인 상담을 나눠서 보여 준다 */
    return consultSnap ?? consultResults(cards.data, mixed, consults.data);
  };
  const results = ready && !failed ? tasks.flatMap(make) : [];
  useEffect(() => {
    if (!frozen && hasConsult && consultReady && !consultFailed) {
      const snap = consultResults(cards.data, mixed, consults.data);
      if (snap.length) onSnapshot?.(snap);
    }
  }, [frozen, hasConsult, consultReady, consultFailed]);
  const openFollowups = hasSnapshotFollowups && !mixed.loading && !mixed.failed ? new Set(mixed.mixed.map((r) => r.id)) : null;
  const steps = tasks.map((task) => task === "today" ? { name: "원 일정", what: "오늘 일정 조회", done: cal.isSuccess && !cal.isFetching }
    : task === "notes" ? { name: "알림장", what: "오늘 초안 조회", done: notes.isSuccess && !notes.isFetching }
      : task === "consult" ? { name: "상담", what: "상담 요청 조회", done: frozen || (cards.isSuccess && !cards.isFetching && consults.isSuccess && !consults.isFetching && !mixed.loading) }
        : { name: "받은함", what: "가는 길 확인", done: true });

  if (failed) return <OnGroup><div className="col" style={{ alignItems: "flex-start", gap: 8 }}><div className="bub ans in" role="alert">업무를 불러오지 못했어요.</div><button type="button" className="pill chipb" onClick={() => { if (hasConsult) { void cards.refetch(); void consults.refetch(); mixed.refetch(); } if (tasks.includes("notes")) { void notes.refetch(); void kids.refetch(); } if (tasks.includes("today")) void cal.refetch(); }}>다시 불러오기</button></div></OnGroup>;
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
          {(!r.rows || r.head) && <p className="ct" style={{ margin: 0 }}>{r.title}</p>}
          {r.rows && <div className="list">{r.rows.map((x) => r.key !== "consult-wait" && x.consultSlots ? (
            <ConsultRow key={x.id} row={x} turnId={turnId} />
          ) : r.key === "consult-wait" ? (
            <LiveWaitRow key={x.id} row={x} live={frozen} />
          ) : x.track === "followup" ? (
            <FollowupRow key={x.id} row={x} finished={frozen && openFollowups !== null && !openFollowups.has(x.id)} />
          ) : x.track === "card" ? (
            <LiveCardRow key={x.id} row={x} live={frozen} />
          ) : (
            <Link key={x.id} to={x.to} state={BACK} className="li" style={{ minHeight: 56, gap: 10, padding: "8px 0" }}>
              <span className="f1" style={{ minWidth: 0 }}><b style={{ display: "block", fontSize: 15, fontWeight: 700, overflowWrap: "anywhere" }}>{x.title}</b><span style={{ fontSize: 14, color: "var(--ink2)", lineHeight: 1.45 }}>{x.line}</span></span>
              <span className="chev"><Chev /></span>
            </Link>
          ))}</div>}
          {r.lines?.map((x, k) => <p key={k} style={{ margin: 0, fontSize: 15 }}>{x}</p>)}
          {r.facts && <Facts rows={r.facts} />}
          {r.go && <div className="bt"><Link to={r.to} className={`btn ${r.rows ? "gray" : "pri"}`}>{r.go}</Link></div>}
        </section>
      ) : r.go && <Link key={r.key} to={r.to} className="pill chipb in">{r.go}</Link>))}
    </OnGroup>
  );
}
