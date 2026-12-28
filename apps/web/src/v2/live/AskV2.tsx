import { useSheetDrag } from "./useSheetDrag";
import { Fragment, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { useStaffAsk } from "@/api/staff";
import { useSession } from "@/app/session";
import { draftReasons, editOnly, type DraftCard } from "./cardState";
import { Chev, Send } from "./Icons";
import { EditField, EvidenceChips, thisWeek, useClassId, useKids, type Evidence } from "./media";
import { useSheetBack } from "@/components/useSheetBack";
import "./AskV2.css";
import { LoadFailLine, Fail } from "./OnState";

/**
 * AI에게 묻기(v2) = 선생님 비서. 12/21 성주 와이어프레임 그대로: 인사 → 지금 확인하면 좋은 업무 칩 → 대화.
 * 대화: 내 말 → 자료 조회 상태 → 결과 요약과 업무 카드(→ 주인 화면).
 * 온은 듣는 중(깜빡임)·생각 중(눈 굴림)·말하는 중(통통)으로 움직이고, 글은 한 글자씩 나온다. 움직임 줄이기 설정이면 바로 다 보여 준다.
 * 업무는 지금 팀 API로 모으고(새 API 없음), 보내기·확정은 선생님이 주인 화면에서 한다.
 * 직접 쓴 글은 모두 POST /staff/ask로 보내고, 업무 카드를 볼지 원 자료로 답할지는 서버의 AI가 고른다.
 */
type Task = "today" | "left" | "notes" | "consult";
type Turn = { id: number; q: string; log?: string; tasks?: Task[]; a?: string; evidence?: Evidence[]; conflict?: boolean; pending?: boolean; error?: boolean };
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
type Mood = "idle" | "think" | "talk" | "happy";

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

const TASKS: { key: Task; label: string }[] = [
  { key: "today", label: "오늘 일정" },
  { key: "left", label: "남은 업무" },
  { key: "notes", label: "알림장 준비" },
  { key: "consult", label: "상담 준비" },
];
const EXAMPLE_QUESTIONS = [
  "이번 주 행사 준비물은?",
  "오늘 우리 반 투약·하원 요청은?",
  "우리 반 알레르기 메모는?",
] as const;
/** 서버가 카드로 보라고 한 답(core/staff_ask.py task_answer)이면 그 카드들. 문장이 다르면 글로 그대로 보여 준다.
 *  투약·귀가 건수가 앞줄에 붙어 오면 마지막 줄이 카드 문장이다(noteBefore). */
const lastLine = (answer: string) => answer.slice(answer.lastIndexOf("\n") + 1);
export const noteBefore = (answer: string) => answer.slice(0, Math.max(0, answer.lastIndexOf("\n")));
export const cardsIn = (answer: string): Task[] => {
  const last = lastLine(answer);
  const found = TASKS.filter((x) => last.includes(`'${x.label}'`));
  return last === `위의 ${found.map((x) => `'${x.label}'`).join(", ")} 버튼에서 바로 볼 수 있어요.` ? found.map((x) => x.key) : [];
};
const who = (c: CardItem) => c.child_name || "반 전체";
const isConsult = (c: CardItem) => c.kind === "consult_slots" || c.kind === "consult_summary" || c.request_type === "consultation" || c.request_type === "consult";
const COUNT = ["", "한", "두", "세", "네"];
const still = () => typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
const wait = (ms: number) => new Promise((r) => setTimeout(r, still() ? 0 : ms));

function useToday(tasks: Task[]) {
  const cls = useClassId();
  const { today } = thisWeek();
  const cards = useQuery({ enabled: tasks.some((t) => t === "left" || t === "consult"), queryKey: ["ask-cards"], queryFn: () => api<{ items: CardItem[] }>("/api/v1/cards?filter=needs_review&size=100").then((r) => r.items) });
  const notes = useQuery({ enabled: tasks.includes("notes"), queryKey: ["ask-notes", cls, today], queryFn: () => loadNotes(cls, today) });
  const cal = useQuery({ enabled: tasks.includes("today"), queryKey: ["ask-cal", today], queryFn: () => api<{ items: Cal[] }>(`/api/v1/calendar?from=${today}&to=${today}`).then((r) => r.items) });
  return { cards, notes, cal };
}

/** 온: 몸은 천천히 숨 쉬고 눈은 가끔 깜빡인다. think = 눈을 굴림, talk = 통통, happy = 끄덕 */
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

/** 온의 말 묶음: 왼쪽에 온(묶음 맨 위에 한 번), 오른쪽에 말풍선들 */
function OnGroup({ mood, children }: { mood: Mood; children: React.ReactNode }) {
  return (
    <div className="row in" style={{ gap: 8, alignItems: "flex-start", width: "100%", minWidth: 0 }}>
      <OnFace size={32} mood={mood} />
      <div className="col" style={{ gap: 8, flex: 1, minWidth: 0, alignItems: "flex-start" }}>{children}</div>
    </div>
  );
}

export default function AskV2() {
  const { user } = useSession();
  const storeKey = historyKey(user?.id);
  const [turns, setTurns] = useState<Turn[]>(() => readHistory(storeKey));
  const [text, setText] = useState("");
  const [quick, setQuick] = useState(false);
  const [open, setOpen] = useState<Task | null>(null);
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
  /* 답이 자라는 동안 맨 아래를 따라간다(위로 올려 읽는 중이면 따라가지 않음) */
  useEffect(() => {
    const el = body.current;
    if (!el) return;
    const ro = new ResizeObserver(() => {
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
    const frame = requestAnimationFrame(() => {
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
      const saved = turns.map((turn) => turn.pending ? { ...turn, pending: false, error: true, a: "답을 받지 못했어요. 다시 시도해 주세요." } : turn).slice(-20);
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
    setQuick(false);
    const id = nextId();
    const chip = TASKS.find((x) => x.label === t);
    if (chip) return addTurn({ id, q: t, tasks: [chip.key] });
    addTurn({ id, q: t, pending: true });
    const put = (x: Partial<Turn>) => setTurns((v) => v.map((o) => (o.id === id ? { ...o, ...x, pending: false } : o)));
    await fetchAnswer(t, put);
  };
  /* 답까지 20초를 넘길 때가 있어 90초를 기다린다(api/staff.ts) */
  const staffAsk = useStaffAsk();
  const fetchAnswer = async (q: string, put: (result: Partial<Turn>) => void) => {
    try {
      const [r] = await Promise.all([staffAsk.mutateAsync(q), wait(700)]);
      const tasks = cardsIn(r.answer);
      put(tasks.length ? { tasks, a: noteBefore(r.answer) || undefined, error: false } : { a: r.answer, evidence: r.evidence, conflict: r.conflict, error: false });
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
      <header className="hd"><div className="f1"><h1>AI에게 묻기</h1></div><div className="acts">{turns.length > 0 && <button type="button" className="pill" disabled={busy} onClick={() => setTurns([])}>대화 지우기</button>}</div></header>
      <main className="main ask" style={{ gap: 14, paddingBottom: quick ? 150 : 110 }}>
        <div ref={body} className="col" style={{ gap: 14 }}>
          <section aria-label="지금 확인하면 좋은 업무" style={{ display: "flex", flexDirection: "column", gap: 12, padding: "4px 2px 0" }}>
            <div className="row" style={{ gap: 12, alignItems: "center" }}>
              <OnFace size={48} mood="idle" />
              <p style={{ fontFamily: "var(--disp)", fontSize: 20, fontWeight: 700, lineHeight: 1.35 }}>선생님, 오늘 무엇을 도와드릴까요?</p>
            </div>
            <details className="card" style={{ padding: "10px 12px", gap: 8 }}>
              <summary style={{ cursor: "pointer", fontSize: 13, fontWeight: 700 }}>어떤 질문을 할 수 있나요?</summary>
              <p className="fn">원이 올린 공지·일정·식단·운영 규정을 물어볼 수 있어요. 오늘 업무와 맡은 반의 투약·하원 요청도 확인할 수 있어요.</p>
              <p className="fn">출석 현황과 다른 반 아이 기록은 답할 수 없어요. 보호자 발송과 일정 확정은 선생님이 해당 화면에서 확인해 주세요.</p>
            </details>
            <p className="fn">바로 확인할 업무</p>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 8 }}>
              {TASKS.map((k) => <button key={k.key} type="button" className="pill chipb" style={{ justifyContent: "center", height: 44 }} onClick={() => ask(k.label)}>{k.label}</button>)}
            </div>
          </section>
          {turns.length > 0 && (
            <div role="separator" aria-label="대화" style={{ display: "flex", alignItems: "center", gap: 10, color: "var(--ink2)", fontSize: 12, margin: "6px 0 2px" }}>
              <span style={{ flex: 1, height: .5, background: "var(--sep)" }} />대화<span style={{ flex: 1, height: .5, background: "var(--sep)" }} />
            </div>
          )}
          {turns.map((t) => (
            <div key={t.id} className="col" style={{ gap: 10 }}>
              {t.log ? <OnGroup mood="happy"><div className="bub ans in">{t.log}</div></OnGroup> : <>
                <div className="bub me in">{t.q}</div>
                {t.tasks && <TaskReply tasks={t.tasks} onOpen={setOpen} />}
                {(!t.tasks || t.a) && <Answer turn={t} onRetry={retry} />}
              </>}
            </div>
          ))}
          <div ref={end} />
        </div>
      </main>
      <form ref={composer} className="bbar ask ask-composer" style={{ display: "flex", flexDirection: "column", gap: 8 }} onSubmit={(e) => { e.preventDefault(); if (!busy) ask(text); }}>
        <p className="fn" style={{ margin: 0 }}>{quick ? "바로 확인할 업무" : "질문 예시 · 누르면 입력창에 채워져요"}</p>
        {quick ? (
          <div id="ask-quick" className="in" style={{ display: "flex", gap: 6, overflowX: "auto", scrollbarWidth: "none", margin: "0 -16px", padding: "0 16px" }}>
            {TASKS.map((k) => <button key={k.key} type="button" className="pill chipb" style={{ height: 34, fontSize: 13, flex: "none" }} onClick={() => ask(k.label)}>{k.label}</button>)}
          </div>
        ) : (
          <div role="group" aria-label="질문 예시" style={{ display: "flex", gap: 6, overflowX: "auto", scrollbarWidth: "none", margin: "0 -16px", padding: "0 16px" }}>
            {EXAMPLE_QUESTIONS.map((question) => <button key={question} type="button" className="pill chipb" style={{ height: 34, fontSize: 13, flex: "none" }} onClick={() => { setText(question); questionInput.current?.focus(); }} aria-label={`${question} 입력창에 채우기`}>{question}</button>)}
          </div>
        )}
        <div className="inp" style={{ paddingLeft: 6, paddingRight: 6, gap: 6 }}>
          <button type="button" aria-label={quick ? "빠른 요청 닫기" : "빠른 요청 열기"} aria-expanded={quick} aria-controls="ask-quick" onClick={() => setQuick((v) => !v)} style={{ width: 34, height: 34, borderRadius: 17, display: "grid", placeItems: "center", color: "var(--ink2)", flex: "none" }}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true" style={{ transform: quick ? "rotate(45deg)" : "none", transition: "transform var(--t2) var(--ease)" }}><path d="M12 5v14" /><path d="M5 12h14" /></svg>
          </button>
          <input ref={questionInput} value={text} maxLength={2000} onChange={(e) => setText(e.target.value)} placeholder="원 자료나 오늘 업무를 물어보세요" aria-label="원 자료나 오늘 업무 질문" style={{ flex: 1, minWidth: 0, background: "transparent", border: 0, outline: "none", font: "inherit", color: "var(--ink)" }} />
          <button type="submit" className={`go${text.trim() && !busy ? "" : " off"}`} aria-label="보내기" disabled={busy}><Send /></button>
        </div>
      </form>
      {open && <TaskSheet task={open} onClose={() => setOpen(null)} onDone={(log) => addTurn({ id: nextId(), q: "", log })} />}
    </>
  );
}

/** 묻는 말의 답: 입력 중 → 한 글자씩 → 근거 */
function Answer({ turn, onRetry }: { turn: Turn; onRetry: (id: number) => void }) {
  const [typed, setTyped] = useState(false);
  if (turn.pending || turn.a === undefined) return <OnGroup mood="think"><Dots /></OnGroup>;
  return (
    <OnGroup mood={typed ? "happy" : "talk"}>
      {turn.conflict && <span className="chip ai in">자료끼리 날짜가 달라요</span>}
      <div className="bub ans in" style={{ whiteSpace: "pre-line" }}><Typed text={turn.a} onDone={() => setTyped(true)} /></div>
      {typed && turn.evidence && turn.evidence.length > 0 && <div className="in"><EvidenceChips items={turn.evidence} /></div>}
      {turn.error && <button type="button" className="pill chipb in" onClick={() => onRetry(turn.id)}>다시 시도</button>}
    </OnGroup>
  );
}

type Result = { key: string; title: string; line: string; go: string; empty?: boolean; urgent?: boolean };

/**
 * 맡긴 일 답. 조회 중에는 실제 요청 상태를 보여 주고, 조회가 끝난 뒤 결과 카드를 보여 준다.
 */
function TaskReply({ tasks, onOpen }: { tasks: Task[]; onOpen: (t: Task) => void }) {
  const { cards, notes, cal } = useToday(tasks);
  const kids = useKids(tasks.includes("notes"));
  const ready = !((tasks.some((t) => t === "left" || t === "consult") && cards.isFetching) || (tasks.includes("notes") && (notes.isFetching || kids.isFetching)) || (tasks.includes("today") && cal.isFetching));
  const failed = (tasks.some((t) => t === "left" || t === "consult") && cards.isError) || (tasks.includes("notes") && (notes.isError || kids.isError)) || (tasks.includes("today") && cal.isError);
  const possessive = (name: string) => {
    const last = name.charCodeAt(name.length - 1) - 0xac00;
    const hasFinal = last >= 0 && last <= 11171 && last % 28 !== 0;
    return `${name}${hasFinal ? "이" : ""}의`;
  };
  const make = (t: Task): Result => {
    if (t === "today") {
      const items = cal.data ?? [];
      const odd = items.filter((e) => e.conflict).length;
      return { key: t, title: "오늘 일정", line: items.length ? `${items.slice(0, 2).map((e) => e.title).join(", ")}${items.length > 2 ? ` 외 ${items.length - 2}개` : ""}${odd ? ` · 날짜 다른 자료 ${odd}개` : ""}` : "오늘 잡힌 원 일정은 없어요", go: "일정 확인하기", empty: !items.length };
    }
    if (t === "left") {
      const items = cards.data ?? [];
      const urgent = items.filter((c) => c.is_urgent);
      return { key: t, title: "남은 업무", line: items.length ? `확인할 글 ${items.length}건${urgent.length ? ` · 긴급 ${urgent.length}건` : ""}` : "지금 확인할 글은 없어요", go: urgent.length ? "긴급부터 확인하기" : "받은함 확인하기", empty: !items.length, urgent: urgent.length > 0 };
    }
    if (t === "notes") {
      const all = notes.data ?? [];
      const needs = all.filter((n) => n.status === "needs_check" && n.open_checks.length > 0);
      const check = needs.length;
      const sent = all.filter((n) => n.status === "sent").length;
      if (!all.length) return { key: t, title: "알림장", line: "오늘 초안이 아직 없어요", go: "알림장 확인하기", empty: true };
      if (check) {
        const names = needs.map((note) => kids.data?.find((kid) => kid.id === note.child_id)?.display_name).filter((name): name is string => !!name);
        const line = names.length === check
          ? `${names.slice(0, 2).map(possessive).join(", ")}${names.length > 2 ? ` 외 ${names.length - 2}명` : ""} 초안 확인이 필요해요.`
          : `${check}명 초안 확인이 필요해요.`;
        return { key: t, title: "알림장", line, go: "알림장 확인하기" };
      }
      return { key: t, title: "알림장", line: sent === all.length ? `${all.length}명 모두 보냈어요` : `${all.length}명분 초안 준비 완료${check ? ` · ${check}명 확인 필요` : ""}`, go: "알림장 확인하기" };
    }
    const items = (cards.data ?? []).filter(isConsult);
    const first = items[0];
    const summary = first?.kind === "consult_summary";
    return { key: t, title: first ? `${who(first)} 상담${items.length > 1 ? ` 외 ${items.length - 1}건` : ""}` : "상담", line: first ? (summary ? "최근 관찰기록 정리 완료" : first.kind === "consult_slots" ? "보호자가 고른 시간을 확정해 주세요" : "확인할 글이 있어요") : "지금 확인할 상담 요청은 없어요", go: "상담 확인하기", empty: !first };
  };
  const results = ready && !failed ? tasks.map(make) : [];
  const steps = tasks.map((task) => task === "today" ? { name: "원 일정", what: "오늘 일정 조회", done: cal.isSuccess && !cal.isFetching }
    : task === "notes" ? { name: "알림장", what: "오늘 초안 조회", done: notes.isSuccess && !notes.isFetching }
      : task === "consult" ? { name: "상담", what: "상담 요청 조회", done: cards.isSuccess && !cards.isFetching }
        : { name: "받은함", what: "확인할 글 조회", done: cards.isSuccess && !cards.isFetching });
  const real = results.filter((r) => !r.empty).length;
  const last = real ? `선생님, ${results.length > 1 ? `${COUNT[real] ?? real} 가지 업무를` : "업무를"} 준비했어요.` : "선생님, 지금 준비할 업무는 없어요.";

  if (failed) return <OnGroup mood="idle"><div className="col" style={{ alignItems: "flex-start", gap: 8 }}><div className="bub ans in" role="alert">업무를 불러오지 못했어요.</div><button type="button" className="pill chipb" onClick={() => { if (tasks.some((t) => t === "left" || t === "consult")) void cards.refetch(); if (tasks.includes("notes")) { void notes.refetch(); void kids.refetch(); } if (tasks.includes("today")) void cal.refetch(); }}>다시 불러오기</button></div></OnGroup>;
  const mood: Mood = ready ? "happy" : "think";
  return (
    <OnGroup mood={mood}>
      <div className="bub ans in">{ready ? "필요한 자료를 확인했어요." : "필요한 자료를 불러오고 있어요."}</div>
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
      {ready && <div className="bub ans in">{last}</div>}
      {ready && results.map((r, i) => (
        <section key={r.key} className="card in" aria-label={r.title} style={{ width: "100%", gap: 4, padding: "14px 16px", animationDelay: `${i * 120}ms` }}>
          <h3 style={{ fontFamily: "var(--disp)", fontSize: 17, fontWeight: 700, display: "flex", alignItems: "center", gap: 6 }}>
            {r.urgent && <span style={{ background: "#FFE1E3", color: "#9B1C25", borderRadius: 999, padding: "1px 7px", fontSize: 11, fontWeight: 800, fontFamily: "var(--body)" }}>긴급</span>}
            {r.title}
          </h3>
          <p style={{ fontSize: 14, color: "var(--ink2)", lineHeight: 1.45 }}>{r.line}</p>
          <button type="button" onClick={() => onOpen(r.key as Task)} className="chipb" style={{ alignSelf: "flex-start", display: "inline-flex", alignItems: "center", gap: 4, marginTop: 6, minHeight: 36, padding: "0 14px", borderRadius: 18, background: r.empty ? "var(--card)" : "var(--tint)", color: r.empty ? "var(--ink)" : "var(--blue-ink)", fontSize: 14, fontWeight: 700 }}>
            {r.go}<span style={{ display: "inline-flex", width: 10 }}><Chev /></span>
          </button>
        </section>
      ))}
    </OnGroup>
  );
}

type Detail = DraftCard & { card: { version: number }; request?: { body?: string; status?: string; risk_level?: string | null }; evidence: Evidence[] };
const TITLE: Record<Task, string> = { today: "오늘 일정", left: "남은 업무", notes: "알림장 확인", consult: "상담 확인" };

/**
 * 대화에서 맡긴 일을 그 자리에서 처리하는 시트(12/21 성주: 페이지 이동 대신 아래에서 올라와 대화 안에서).
 * 처리는 지금 팀 API 그대로: 카드 결정 POST /cards/{id}/decisions, 알림장 PATCH /daily-notes/{id}, 보내기 POST /daily-notes/send.
 * 보내기·승인은 선생님이 누를 때만 하고, 끝나면 대화에 온의 한 줄로 남긴다.
 */
function TaskSheet({ task, onClose, onDone }: { task: Task; onClose: () => void; onDone: (log: string) => void }) {
  useSheetBack(true, onClose);
  const dialog = useRef<HTMLDivElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  useEffect(() => {
    const viewport = window.visualViewport;
    const node = dialog.current;
    if (!viewport || !node) return;
    const update = () => {
      const keyboard = Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop);
      node.style.setProperty("--ask-keyboard-offset", `${keyboard}px`);
    };
    update();
    viewport.addEventListener("resize", update);
    viewport.addEventListener("scroll", update);
    window.addEventListener("resize", update);
    return () => {
      viewport.removeEventListener("resize", update);
      viewport.removeEventListener("scroll", update);
      window.removeEventListener("resize", update);
      node.style.removeProperty("--ask-keyboard-offset");
    };
  }, []);
  useEffect(() => {
    const node = dialog.current;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const selector = "a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex='-1'])";
    const focusable = () => [...(node?.querySelectorAll<HTMLElement>(selector) ?? [])].filter((el) => el.getClientRects().length > 0);
    focusable()[0]?.focus();
    const oldOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const keydown = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.preventDefault(); closeRef.current(); return; }
      if (e.key !== "Tab" || !node) return;
      const items = focusable();
      if (!items.length) { e.preventDefault(); node.focus(); return; }
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && (document.activeElement === first || !node.contains(document.activeElement))) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && (document.activeElement === last || !node.contains(document.activeElement))) { e.preventDefault(); first.focus(); }
    };
    window.addEventListener("keydown", keydown);
    return () => {
      window.removeEventListener("keydown", keydown);
      document.body.style.overflow = oldOverflow;
      previous?.focus();
    };
  }, []);
  const sc = useSheetDrag(onClose);
  return (
    <div className="ask">
      <div className="scrim ask-fade" onClick={() => void sc.close()} />
      <div ref={dialog} className="sheet ask-up" role="dialog" aria-modal="true" aria-label={TITLE[task]} tabIndex={-1} style={{ bottom: "var(--ask-keyboard-offset, 0px)", maxHeight: "calc(86% - var(--ask-keyboard-offset, 0px))", overflow: "auto", zIndex: 40 }}>
        {sc.grab}
        <div className="sh"><h2>{TITLE[task]}</h2><button type="button" onClick={onClose} style={{ fontSize: 14, color: "var(--ink2)", minHeight: 44, padding: "0 4px" }}>닫기</button></div>
        {task === "notes" && <NotesPane onDone={(log, end) => { onDone(log); if (end) onClose(); }} />}
        {(task === "left" || task === "consult") && <CardsPane consult={task === "consult"} onDone={(log) => { onDone(log); onClose(); }} />}
        {task === "today" && <TodayPane />}
      </div>
    </div>
  );
}

const sm = { height: 40, fontSize: 14, borderRadius: 12, whiteSpace: "nowrap" as const };

/** 그 사이 바뀌어 막힌 일(409)이면 새로 불러오고 서버가 준 까닭을 보인다. 그대로 두면 옛 판으로 계속 막힌다 */
const stale = (e: unknown, refresh: () => unknown) => {
  if (!(e instanceof ApiError && e.status === 409)) return undefined;
  void refresh();
  return `${e.message} 최신 내용을 새로 불러왔어요.`;
};

function NotesPane({ onDone }: { onDone: (log: string, end?: boolean) => void }) {
  const { notes } = useToday(["notes"]);
  const kids = useKids();
  const cls = useClassId();
  const { today } = thisWeek();
  const qc = useQueryClient();
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [ask, setAsk] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [editValues, setEditValues] = useState<string[]>([]);
  const name = (id: string) => kids.data?.find((k) => k.id === id)?.display_name ?? "아이";
  const all = notes.data ?? [];
  const check = all.filter((n) => n.status !== "ready" && n.status !== "sent");
  const ready = all.filter((n) => n.status === "ready").length;
  const allReady = all.length > 0 && ready === all.length;
  const refresh = () => qc.invalidateQueries();
  const fix = async (n: Note, edited?: string[]) => {
    setBusy(n.id); setErr("");
    try {
      await api(`/api/v1/daily-notes/${n.id}`, { method: "PATCH", body: JSON.stringify({ version: n.version, resolved_checks: n.open_checks.map((x) => x.id), confirm: true, ...(edited && n.content ? { content: { items: n.content.items.map((line, i) => ({ ...line, value: edited[i].trim() })) } } : {}) }) });
      await refresh();
      setEditing(null);
      setEditValues([]);
      onDone(`${name(n.child_id)} 알림장을 확인했어요.`);
    } catch (e) { setErr(stale(e, refresh) ?? "저장하지 못했어요. 다시 눌러 주세요."); } finally { setBusy(""); }
  };
  const send = async () => {
    setBusy("send"); setErr("");
    try {
      const latest = await loadNotes(cls, today);
      const seen = new Map(all.map((n) => [n.id, n.version]));
      if (latest.length !== all.length || latest.some((n) => !seen.has(n.id) || seen.get(n.id) !== n.version || n.status !== "ready" || n.open_checks.length)) {
        throw new Error("알림장이 바뀌었거나 확인하지 않은 초안이 있어요. 모두 확인한 뒤 다시 보내 주세요.");
      }
      const r = await api<{ sent_count: number }>("/api/v1/daily-notes/send", { method: "POST", body: JSON.stringify({ classroom_id: cls, note_date: today }) });
      if (!r.sent_count) throw new Error("보낸 알림장이 없어요. 최신 상태를 확인해 주세요.");
      await refresh();
      setAsk(false);
      onDone(`알림장 ${r.sent_count}명을 보냈어요.`, true);
    } catch (e) { setErr(stale(e, refresh) ?? (e instanceof Error && !(e instanceof ApiError) ? e.message : "보내지 못했어요. 다시 눌러 주세요.")); } finally { setBusy(""); }
  };
  if (notes.isLoading) return <p className="fn">알림장을 불러오고 있어요…</p>;
  if (notes.isError) return <LoadFailLine text="알림장을 불러오지 못했어요" onRetry={() => void notes.refetch()} />;
  return (
    <>
      <p className="fn">{check.length ? `${check.length}명의 초안과 내용을 확인해 주세요. 모두 확인하면 반 전체에 보낼 수 있어요.` : allReady ? `${ready}명 알림장을 모두 확인했어요.` : "확인할 알림장이 없어요."}</p>
      {check.map((n) => {
        const c = n.open_checks[0]; /* 확인을 누르면 이 아이 것이 모두 끝나므로 확인할 것을 모두 보인다 */
        return (
          <section key={n.id} className="card in" style={{ gap: 8, background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }}>
            <b style={{ fontSize: 15 }}>{name(n.child_id)}</b>
            {!editing && n.content?.items.map((line, i) => <p key={`${line.key}${i}`} style={{ fontSize: 14, lineHeight: 1.5 }}><b>{line.label}</b> {line.value}</p>)}
            {n.open_checks.map((x) => (
              <Fragment key={x.id}>
                <p style={{ fontSize: 14, lineHeight: 1.5 }}>{x.problem}</p>
                {x.sentence && <p style={{ fontSize: 14, lineHeight: 1.5, background: "var(--card)", borderRadius: 10, padding: "8px 10px" }}>{x.sentence}</p>}
              </Fragment>
            ))}
            {editing === n.id ? (
              <div className="col" style={{ gap: 8 }}>
                {n.content?.items.map((line, i) => <EditField key={`${line.key}${i}`} label={line.label} max={2000} value={editValues[i] ?? ""} onChange={(value) => setEditValues((current) => current.map((item, index) => index === i ? value : item))} />)}
                {!n.content?.items.length && <p className="fn" role="alert">알림장 본문을 불러오지 못해 여기서 고칠 수 없어요.</p>}
                <div className="row" style={{ gap: 6 }}>
                  <button type="button" className="btn gray f1" style={{ ...sm, background: "var(--card)" }} disabled={!!busy} onClick={() => { setEditing(null); setEditValues([]); }}>취소</button>
                  <button type="button" className="btn pri" style={{ ...sm, flex: 2 }} disabled={!!busy || !n.content?.items.length || editValues.some((value) => !value.trim())} onClick={() => fix(n, editValues)}>{busy === n.id ? "저장하고 있어요" : "고친 문장으로 확인"}</button>
                </div>
              </div>
            ) : (
              <div className="row" style={{ gap: 6 }}>
                <button type="button" className="btn gray f1" style={{ ...sm, background: "var(--card)" }} disabled={!!busy} onClick={() => { if (!n.content?.items.length) { setErr("알림장 본문을 불러오지 못해 고칠 수 없어요."); return; } setErr(""); setEditing(n.id); setEditValues(n.content.items.map((line) => line.value)); }}>직접 고치기</button>
                <button type="button" className="btn pri" style={{ ...sm, flex: 2 }} disabled={!!busy || !n.content?.items.length} onClick={() => fix(n)}>{busy === n.id ? "저장하고 있어요" : c?.action ?? "확인했어요"}</button>
              </div>
            )}
          </section>
        );
      })}
      {allReady && (ask ? (
        <div className="card in" style={{ gap: 8, background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }}>
          <p style={{ fontSize: 15, fontWeight: 700 }}>확인한 {ready}명의 알림장을 반 전체에 보낼까요?</p>
          <p className="fn">보낸 뒤에는 보호자 앱에 바로 보여요.</p>
          <div className="row" style={{ gap: 6 }}>
            <button type="button" className="btn gray f1" style={{ ...sm, background: "var(--card)" }} onClick={() => setAsk(false)}>취소</button>
            <button type="button" className="btn pri" style={{ ...sm, flex: 2 }} disabled={!!busy} onClick={send}>{busy === "send" ? "보내고 있어요" : "보내기"}</button>
          </div>
        </div>
      ) : <button type="button" className="btn pri" style={{ height: 48 }} onClick={() => setAsk(true)}>알림장 {ready}명 일괄 발송</button>)}
      {err && <Fail>{err}</Fail>}
    </>
  );
}

function CardsPane({ consult, onDone }: { consult: boolean; onDone: (log: string) => void }) {
  const { cards } = useToday([consult ? "consult" : "left"]);
  const [open, setOpen] = useState<string | null>(null);
  const [limit, setLimit] = useState(20);
  const items = [...(cards.data ?? [])].filter((c) => !consult || isConsult(c)).sort((a, b) => Number(!!b.is_urgent) - Number(!!a.is_urgent));
  if (cards.isLoading) return <p className="fn">받은 글을 불러오고 있어요…</p>;
  if (cards.isError) return <LoadFailLine text="받은 글을 불러오지 못했어요" onRetry={() => void cards.refetch()} />;
  if (!items.length) return <p className="fn">{consult ? "지금 확인할 상담 요청은 없어요." : "지금 확인할 글은 없어요."}</p>;
  return (
    <div className="list">
      {items.slice(0, limit).map((c) => {
        const on = open === c.id;
        return (
          <div key={c.id} style={{ borderTop: ".5px solid var(--sep)" }}>
            <button type="button" aria-expanded={on} onClick={() => setOpen(on ? null : c.id)} style={{ display: "flex", alignItems: "center", gap: 8, width: "100%", minHeight: 48, padding: "8px 0", textAlign: "left", fontSize: 15 }}>
              {c.is_urgent && <span style={{ background: "#FFE1E3", color: "#9B1C25", borderRadius: 999, padding: "1px 7px", fontSize: 11, fontWeight: 800, flex: "none" }}>긴급</span>}
              <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", fontWeight: on ? 700 : 500 }}>{who(c)} · {c.title}</span>
              <span style={{ display: "inline-flex", width: 10, color: "var(--ink3)", transform: on ? "rotate(-90deg)" : "rotate(90deg)", transition: "transform var(--t2) var(--ease)" }}><Chev /></span>
            </button>
            {on && <CardBody c={c} onDone={(log) => { setOpen(null); onDone(log); }} />}
          </div>
        );
      })}
      {items.length > limit && <button type="button" className="fn" style={{ padding: "12px 0", color: "var(--blue-ink)", fontWeight: 700, alignSelf: "flex-start" }} onClick={() => setLimit((value) => value + 20)}>대화 안에서 {Math.min(20, items.length - limit)}건 더 보기</button>}
    </div>
  );
}

function CardBody({ c, onDone }: { c: CardItem; onDone: (log: string) => void }) {
  const q = useQuery({ queryKey: ["v2-card", c.id], queryFn: () => api<Detail>(`/api/v1/cards/${c.id}`) });
  const qc = useQueryClient();
  const [edit, setEdit] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const d = q.data;
  if (q.isLoading) return <p className="fn" style={{ padding: "0 0 12px" }}>불러오고 있어요…</p>;
  if (!d && q.isError) return <LoadFailLine text="상세 내용을 불러오지 못했어요" onRetry={() => void q.refetch()} />;
  if (!d) return <p className="fn" style={{ padding: "0 0 12px" }}>상세 내용을 불러오고 있어요</p>;
  const draft = d.card.draft?.text ?? "";
  const reasons = draftReasons(d);
  const same = editOnly(d) && (edit ?? draft).trim() === draft.trim(); /* 고치지 않으면 서버가 보내기를 막는 초안 */
  /* 답장을 쓰는 카드가 아니면 여기서 보낼 수 없다. 처리하는 화면으로 보낸다(글 화면이 종류에 맞는 곳으로 이어 준다) */
  const waits = d.request?.status === "escalated" ? "원장님 지시를 기다리는 글이에요." : d.request?.risk_level === "uncertain" ? "급한 일인지 먼저 정해야 하는 글이에요." : "";
  const elsewhere = !!waits || (c.kind !== "reply_draft" && c.kind !== "consult_slots");
  const send = async () => {
    setBusy(true); setErr("");
    try {
      await api(`/api/v1/cards/${c.id}/decisions`, { method: "POST", body: JSON.stringify({ version: d.card.version, decision: edit !== null ? "edit_approve" : "approve", ...(edit !== null ? { edited_content: { text: edit } } : {}) }) });
      await qc.invalidateQueries();
      onDone(`${who(c)}${isConsult(c) ? " 상담" : ""} 답장을 보냈어요.`);
    } catch (e) { setErr(stale(e, () => qc.invalidateQueries()) ?? "보내지 못했어요. 받은함에서 다시 확인해 주세요."); } finally { setBusy(false); }
  };
  return (
    <div className="in" style={{ display: "flex", flexDirection: "column", gap: 8, padding: "0 0 14px" }}>
      {d.request?.body && <p style={{ fontSize: 14, lineHeight: 1.5, color: "var(--ink2)", background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)", borderRadius: 10, padding: "8px 10px" }}>{d.request.body}</p>}
      {c.kind === "consult_slots" ? (
        /* 시간을 확정하는 카드에는 답장을 보낼 수 없다(서버 409). 받은함 글에서 확정한다 */
        <>
          <p className="fn">보호자가 고른 시간을 받은함에서 확정해 주세요.</p>
          <Link to={`/teacher/inbox/${c.id}`} replace className="btn pri" style={sm}>상담 시간 확정하러 가기</Link>
        </>
      ) : elsewhere ? (
        <>
          <p className="fn">{waits || (c.kind === "director_report" ? "원장님이 확인하는 글이에요." : "여기서 답장을 보내는 글이 아니에요.")}</p>
          <Link to={`/teacher/inbox/${c.id}`} replace className="btn pri" style={sm}>열어 보기</Link>
        </>
      ) : draft ? (
        <>
          <p className="fn" style={{ color: "var(--lav)", fontWeight: 700 }}>AI 답장 초안</p>
          {reasons.length > 0 && <p className="fn" style={{ whiteSpace: "pre-line" }}>{reasons.join("\n")}</p>}
          {edit === null ? <p style={{ fontSize: 15, lineHeight: 1.55 }}>{draft}</p> : <EditField label="답장" max={2000} value={edit} onChange={setEdit} />}
          {d.evidence?.length > 0 && <EvidenceChips items={d.evidence} />}
          <div className="row" style={{ gap: 6 }}>
            {edit === null
              ? <button type="button" className="btn gray f1" style={sm} onClick={() => setEdit(draft)}>고치기</button>
              : <button type="button" className="btn gray f1" style={sm} onClick={() => setEdit(null)}>취소</button>}
            <button type="button" className="btn pri" style={{ ...sm, flex: 2 }} disabled={busy || !!same || (edit !== null && !edit.trim())} onClick={send}>{busy ? "보내고 있어요" : same ? "고친 뒤 보낼 수 있어요" : edit !== null ? "고친 대로 보내기" : "이대로 보내기"}</button>
          </div>
        </>
      ) : (
        <>
          <p className="fn" style={{ whiteSpace: "pre-line" }}>{reasons.length ? reasons.join("\n") : "AI 초안이 없어 여기서 직접 답장을 작성해 주세요."}</p>
          <EditField label="답장 직접 작성" max={2000} value={edit ?? ""} onChange={setEdit} />
          <button type="button" className="btn pri" style={sm} disabled={busy || !edit?.trim()} onClick={send}>{busy ? "보내고 있어요" : "작성한 답장 보내기"}</button>
        </>
      )}
      {err && <Fail>{err}</Fail>}
    </div>
  );
}

function TodayPane() {
  const { cal } = useToday(["today"]);
  const items = cal.data ?? [];
  if (cal.isLoading) return <p className="fn">일정을 불러오고 있어요…</p>;
  if (cal.isError) return <LoadFailLine text="일정을 불러오지 못했어요" onRetry={() => void cal.refetch()} />;
  return (
    <>
      {items.length ? (
        <div className="list">
          {items.map((e, i) => (
            <div key={`${e.title}${i}`} className="li" style={{ minHeight: 48 }}>
              <span style={{ flex: 1, minWidth: 0, fontSize: 15 }}>{e.title}</span>
              {e.conflict && <span className="chip ai">자료끼리 날짜가 달라요</span>}
            </div>
          ))}
        </div>
      ) : <p className="fn">오늘 잡힌 원 일정은 없어요.</p>}
    </>
  );
}
