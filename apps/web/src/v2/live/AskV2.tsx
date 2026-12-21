import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { Chev, Send } from "./Icons";
import { EditField, EvidenceChips, thisWeek, useClassId, useKids, type Evidence } from "./media";
import "./AskV2.css";

/**
 * AI에게 묻기(v2) = 선생님 비서. 12/21 성주 와이어프레임 그대로: 인사 → 지금 확인하면 좋은 업무 칩 → 대화.
 * 대화: 내 말 → (입력 중) 온 "네, …준비하고 있어요" → AI별 진행 줄(✓) → "선생님, 두 가지 업무를 준비했어요" → 업무 카드(→ 주인 화면).
 * 온은 듣는 중(깜빡임)·생각 중(눈 굴림)·말하는 중(통통)으로 움직이고, 글은 한 글자씩 나온다. 움직임 줄이기 설정이면 바로 다 보여 준다.
 * 업무는 지금 팀 API로 모으고(새 API 없음), 보내기·확정은 선생님이 주인 화면에서 한다. 묻는 말은 POST /staff/ask.
 */
type Task = "today" | "left" | "notes" | "consult";
type Turn = { id: number; q: string; log?: string; tasks?: Task[]; a?: string; evidence?: Evidence[]; conflict?: boolean; pending?: boolean };
type CardItem = { id: string; kind: string; request_type?: string | null; child_name?: string | null; title: string; is_urgent?: boolean };
type Note = { id: string; child_id: string; status: string; version: number; open_checks: { id: string; problem: string; action?: string | null; sentence?: string | null }[] };
type Cal = { date: string; title: string; conflict?: boolean };
type Mood = "idle" | "think" | "talk" | "happy";

const TASKS: { key: Task; label: string }[] = [
  { key: "today", label: "오늘 일정" },
  { key: "left", label: "남은 업무" },
  { key: "notes", label: "알림장 준비" },
  { key: "consult", label: "상담 준비" },
];
/* 일을 맡기는 말이면 업무별로 나눈다. 묻는 말(언제·뭐·어떻게)은 /staff/ask로 보낸다 */
const ORDER = /(준비|정리|챙겨|모아|보여|확인해)/;
const KEYS: [Task, RegExp][] = [["notes", /알림장/], ["consult", /상담/], ["today", /일정/], ["left", /(남은|할 일|업무|받은함)/]];
const route = (t: string): Task[] => {
  const chip = TASKS.find((x) => x.label === t);
  if (chip) return [chip.key];
  return ORDER.test(t) ? KEYS.filter(([, re]) => re.test(t)).map(([k]) => k) : [];
};
const who = (c: CardItem) => c.child_name || "반 전체";
const isConsult = (c: CardItem) => c.kind === "consult_slots" || c.kind === "consult_summary" || c.request_type === "consultation" || c.request_type === "consult";
const COUNT = ["", "한", "두", "세", "네"];
const still = () => typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
const wait = (ms: number) => new Promise((r) => setTimeout(r, still() ? 0 : ms));

function useToday() {
  const cls = useClassId();
  const { today } = thisWeek();
  const cards = useQuery({ queryKey: ["ask-cards"], queryFn: () => api<{ items: CardItem[] }>("/api/v1/cards?filter=needs_review&size=100").then((r) => r.items) });
  const notes = useQuery({ queryKey: ["ask-notes", cls, today], queryFn: () => api<{ items: Note[] }>(`/api/v1/daily-notes?date=${today}&classroom_id=${cls}&size=100`).then((r) => r.items) });
  const cal = useQuery({ queryKey: ["ask-cal", today], queryFn: () => api<{ items: Cal[] }>(`/api/v1/calendar?from=${today}&to=${today}`).then((r) => r.items) });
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
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [quick, setQuick] = useState(false);
  const [open, setOpen] = useState<Task | null>(null);
  const seq = useRef(0);
  const body = useRef<HTMLDivElement>(null);
  const end = useRef<HTMLDivElement>(null);
  /* 답이 자라는 동안 맨 아래를 따라간다(위로 올려 읽는 중이면 따라가지 않음) */
  useEffect(() => {
    const el = body.current;
    if (!el) return;
    const ro = new ResizeObserver(() => {
      const sc = el.closest(".main") as HTMLElement | null;
      const near = !sc || sc.scrollHeight - sc.scrollTop - sc.clientHeight < 220;
      if (near) end.current?.scrollIntoView({ behavior: still() ? "auto" : "smooth", block: "end" });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const ask = async (q: string) => {
    const t = q.trim();
    if (!t) return;
    setText("");
    setQuick(false);
    const id = ++seq.current;
    const tasks = route(t);
    if (tasks.length) return setTurns((v) => [...v, { id, q: t, tasks }]);
    setTurns((v) => [...v, { id, q: t, pending: true }]);
    const put = (x: Partial<Turn>) => setTurns((v) => v.map((o) => (o.id === id ? { ...o, ...x, pending: false } : o)));
    try {
      const [r] = await Promise.all([api<{ answer: string; evidence: Evidence[]; conflict: boolean }>("/api/v1/staff/ask", { method: "POST", body: JSON.stringify({ question: t }) }), wait(700)]);
      put({ a: r.answer, evidence: r.evidence, conflict: r.conflict });
    } catch {
      put({ a: "답을 가져오지 못했어요. 다시 물어봐 주세요." });
    }
  };
  const busy = turns.some((t) => t.pending);
  return (
    <>
      <header className="hd"><div className="f1"><h1>AI에게 묻기</h1></div><div className="acts" /></header>
      <main className="main ask" style={{ gap: 14, paddingBottom: quick ? 150 : 110 }}>
        <div ref={body} className="col" style={{ gap: 14 }}>
          <section aria-label="지금 확인하면 좋은 업무" style={{ display: "flex", flexDirection: "column", gap: 12, padding: "4px 2px 0" }}>
            <div className="row" style={{ gap: 12, alignItems: "center" }}>
              <OnFace size={48} mood="idle" />
              <p style={{ fontFamily: "var(--disp)", fontSize: 20, fontWeight: 700, lineHeight: 1.35 }}>선생님, 오늘 무엇을 도와드릴까요?</p>
            </div>
            <p className="fn">지금 확인하면 좋은 업무</p>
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
                {t.tasks ? <TaskReply tasks={t.tasks} onOpen={setOpen} /> : <Answer turn={t} />}
              </>}
            </div>
          ))}
          <div ref={end} />
        </div>
      </main>
      <form className="bbar ask" style={{ display: "flex", flexDirection: "column", gap: 8 }} onSubmit={(e) => { e.preventDefault(); if (!busy) ask(text); }}>
        {quick && (
          <div id="ask-quick" className="in" style={{ display: "flex", gap: 6, overflowX: "auto", scrollbarWidth: "none", margin: "0 -16px", padding: "0 16px" }}>
            {TASKS.map((k) => <button key={k.key} type="button" className="pill chipb" style={{ height: 34, fontSize: 13, flex: "none" }} onClick={() => ask(k.label)}>{k.label}</button>)}
          </div>
        )}
        <div className="inp" style={{ paddingLeft: 6, paddingRight: 6, gap: 6 }}>
          <button type="button" aria-label={quick ? "빠른 요청 닫기" : "빠른 요청 열기"} aria-expanded={quick} aria-controls="ask-quick" onClick={() => setQuick((v) => !v)} style={{ width: 34, height: 34, borderRadius: 17, display: "grid", placeItems: "center", color: "var(--ink2)", flex: "none" }}>
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden="true" style={{ transform: quick ? "rotate(45deg)" : "none", transition: "transform .2s ease-out" }}><path d="M12 5v14" /><path d="M5 12h14" /></svg>
          </button>
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="무엇이든 말씀해 주세요" aria-label="질문이나 맡길 일" style={{ flex: 1, minWidth: 0, background: "transparent", border: 0, outline: "none", font: "inherit", color: "var(--ink)" }} />
          <button type="submit" className={`go${text.trim() && !busy ? "" : " off"}`} aria-label="보내기" disabled={busy}><Send /></button>
        </div>
      </form>
      {open && <TaskSheet task={open} onClose={() => setOpen(null)} onDone={(log) => setTurns((v) => [...v, { id: ++seq.current, q: "", log }])} />}
    </>
  );
}

/** 묻는 말의 답: 입력 중 → 한 글자씩 → 근거 */
function Answer({ turn }: { turn: Turn }) {
  const [typed, setTyped] = useState(false);
  if (turn.pending || turn.a === undefined) return <OnGroup mood="think"><Dots /></OnGroup>;
  return (
    <OnGroup mood={typed ? "happy" : "talk"}>
      {turn.conflict && <span className="chip ai in">자료끼리 날짜가 달라요</span>}
      <div className="bub ans in"><Typed text={turn.a} onDone={() => setTyped(true)} /></div>
      {typed && turn.evidence && turn.evidence.length > 0 && <div className="in"><EvidenceChips items={turn.evidence} /></div>}
    </OnGroup>
  );
}

type Step = [string, string];
type Result = { key: string; title: string; line: string; to: string; go: string; steps: Step[]; empty?: boolean; urgent?: boolean };

/**
 * 맡긴 일 답. 순서: 입력 중 → 대답 쓰기 → 진행 줄 하나씩(돌다가 ✓) → 입력 중 → 정리 한 줄 쓰기 → 카드가 차례로.
 * 데이터가 늦으면 진행 줄 첫 칸이 돌면서 기다린다.
 */
function TaskReply({ tasks, onOpen }: { tasks: Task[]; onOpen: (t: Task) => void }) {
  const { cards, notes, cal } = useToday();
  const ready = !((tasks.some((t) => t === "left" || t === "consult") && cards.isLoading) || (tasks.includes("notes") && notes.isLoading) || (tasks.includes("today") && cal.isLoading));
  const failed = cards.isError || notes.isError || cal.isError;
  const make = (t: Task): Result => {
    if (t === "today") {
      const items = cal.data ?? [];
      const odd = items.filter((e) => e.conflict).length;
      return { key: t, title: "오늘 일정", line: items.length ? `${items.slice(0, 2).map((e) => e.title).join(", ")}${items.length > 2 ? ` 외 ${items.length - 2}개` : ""}${odd ? ` · 날짜 다른 자료 ${odd}개` : ""}` : "오늘 잡힌 원 일정은 없어요", to: "/teacher/calendar", go: "일정 보기", steps: [["스케줄 AI", "원 일정 조회"]], empty: !items.length };
    }
    if (t === "left") {
      const items = cards.data ?? [];
      const urgent = items.filter((c) => c.is_urgent);
      return { key: t, title: "남은 업무", line: items.length ? `확인할 글 ${items.length}건${urgent.length ? ` · 긴급 ${urgent.length}건` : ""}` : "지금 확인할 글은 없어요", to: urgent.length === 1 ? `/teacher/inbox/${urgent[0].id}` : "/teacher/inbox", go: urgent.length ? "긴급부터 보기" : "받은함 보기", steps: [["슈퍼바이저", "받은 글 분류"], ["답변 AI", "답장 초안 준비"]], empty: !items.length, urgent: urgent.length > 0 };
    }
    if (t === "notes") {
      const all = notes.data ?? [];
      const check = all.filter((n) => n.status === "needs_check").length;
      const sent = all.filter((n) => n.status === "sent").length;
      if (!all.length) return { key: t, title: "알림장", line: "오늘 초안이 아직 없어요", to: "/teacher/notes", go: "알림장 쓰기", steps: [["알림장 AI", "오늘 초안 조회"]], empty: true };
      return { key: t, title: "알림장", line: sent === all.length ? `${all.length}명 모두 보냈어요` : `${all.length}명분 초안 준비 완료${check ? ` · ${check}명 확인 필요` : ""}`, to: "/teacher/notes/check", go: "확인하기", steps: [["사진 AI", "확인된 사진 조회"], ["알림장 AI", "초안 준비"]] };
    }
    const items = (cards.data ?? []).filter(isConsult);
    const first = items[0];
    const summary = first?.kind === "consult_summary";
    return { key: t, title: first ? `${who(first)} 상담${items.length > 1 ? ` 외 ${items.length - 1}건` : ""}` : "상담", line: first ? (summary ? "최근 관찰기록 정리 완료" : "상담 시간 후보 준비 완료") : "지금 확인할 상담 요청은 없어요", to: first && items.length === 1 ? `/teacher/inbox/${first.id}` : "/teacher/inbox", go: summary ? "상담자료 보기" : "상담 확인하기", steps: [["스케줄 AI", summary ? "상담자료 준비" : "상담 시간 후보 준비"]], empty: !first };
  };
  const results = ready && !failed ? tasks.map(make) : [];
  const steps = results.flatMap((r) => r.steps).filter((s, i, a) => a.findIndex((x) => x[0] === s[0] && x[1] === s[1]) === i);
  const real = results.filter((r) => !r.empty).length;
  const hello = tasks.includes("notes") ? "네, 오늘 남겨주신 기록을 바탕으로 준비하고 있어요." : "네, 바로 준비할게요.";
  const last = real ? `선생님, ${results.length > 1 ? `${COUNT[real] ?? real} 가지 업무를` : "업무를"} 준비했어요.` : "선생님, 지금 준비할 업무는 없어요.";

  /* 0 입력 중 · 2 진행 줄 · 5 정리 한 줄과 카드 (12/21 성주: 타이핑은 줄이고 입력 중 표시만) */
  const [phase, setPhase] = useState(still() ? 2 : 0);
  const [shown, setShown] = useState(0);
  useEffect(() => {
    if (phase === 0) { const id = setTimeout(() => setPhase(2), 600); return () => clearTimeout(id); }
    if (phase === 2 && steps.length) {
      if (shown >= steps.length) { const id = setTimeout(() => setPhase(5), still() ? 0 : 350); return () => clearTimeout(id); }
      const id = setTimeout(() => setShown((n) => n + 1), still() ? 0 : 650);
      return () => clearTimeout(id);
    }
  }, [phase, shown, steps.length]);

  if (failed) return <OnGroup mood="idle"><div className="bub ans in">업무를 불러오지 못했어요. 잠시 뒤 다시 말씀해 주세요.</div></OnGroup>;
  const mood: Mood = phase < 5 ? "think" : "happy";
  return (
    <OnGroup mood={mood}>
      {phase === 0 ? <Dots /> : <div className="bub ans in">{hello}</div>}
      {phase >= 2 && (
        <ul aria-live="polite" className="in" style={{ listStyle: "none", margin: 0, padding: "2px 4px", display: "flex", flexDirection: "column", gap: 8 }}>
          {(steps.length ? steps.slice(0, Math.min(steps.length, shown + 1)) : [["", "업무를 모으고 있어요"] as Step]).map(([name, what], i) => {
            const ok = steps.length > 0 && i < shown;
            return (
              <li key={`${name}${what}`} className="in" style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 14, color: ok ? "var(--ink)" : "var(--ink2)" }}>
                {ok ? (
                  <span className="tick" aria-hidden="true" style={{ width: 18, height: 18, borderRadius: 9, flex: "none", display: "grid", placeItems: "center", background: "var(--mint-tint)", color: "var(--ok)" }}>
                    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round"><path d="M20 6 9 17l-5-5" /></svg>
                  </span>
                ) : <span className="spin" aria-hidden="true" style={{ flex: "none" }} />}
                <span>{name && <b style={{ fontWeight: 700 }}>{name}</b>}{name && " · "}{what}</span>
                <span className="sr-only">{ok ? "끝남" : "진행 중"}</span>
              </li>
            );
          })}
        </ul>
      )}
      {phase >= 5 && <div className="bub ans in">{last}</div>}
      {phase >= 5 && results.map((r, i) => (
        <section key={r.key} className="card in" aria-label={r.title} style={{ width: "100%", gap: 4, padding: "14px 16px", animationDelay: `${i * 120}ms` }}>
          <h3 style={{ fontFamily: "var(--disp)", fontSize: 17, fontWeight: 700, display: "flex", alignItems: "center", gap: 6 }}>
            {r.urgent && <span style={{ background: "#FFE1E3", color: "#9B1C25", borderRadius: 999, padding: "1px 7px", fontSize: 11, fontWeight: 800, fontFamily: "var(--body)" }}>긴급</span>}
            {r.title}
          </h3>
          <p style={{ fontSize: 14, color: "var(--ink2)", lineHeight: 1.45 }}>{r.line}</p>
          {r.empty ? <Link to={r.to} className="chipb" style={{ alignSelf: "flex-start", display: "inline-flex", alignItems: "center", gap: 4, marginTop: 6, minHeight: 36, padding: "0 14px", borderRadius: 18, background: "var(--fill)", color: "var(--ink)", fontSize: 14, fontWeight: 700 }}>{r.go}<span style={{ display: "inline-flex", width: 10 }}><Chev /></span></Link> : <button type="button" onClick={() => onOpen(r.key as Task)} className="chipb" style={{ alignSelf: "flex-start", display: "inline-flex", alignItems: "center", gap: 4, marginTop: 6, minHeight: 36, padding: "0 14px", borderRadius: 18, background: r.empty ? "var(--fill)" : "var(--tint)", color: r.empty ? "var(--ink)" : "var(--blue-ink)", fontSize: 14, fontWeight: 700 }}>
            {r.go}<span style={{ display: "inline-flex", width: 10 }}><Chev /></span>
          </button>}
        </section>
      ))}
    </OnGroup>
  );
}

type Detail = { card: { version: number; draft: { text?: string; risk_reason?: string } }; request?: { body?: string }; evidence: Evidence[] };
const TITLE: Record<Task, string> = { today: "오늘 일정", left: "남은 업무", notes: "알림장 확인", consult: "상담 확인" };

/**
 * 대화에서 맡긴 일을 그 자리에서 처리하는 시트(12/21 성주: 페이지 이동 대신 아래에서 올라와 대화 안에서).
 * 처리는 지금 팀 API 그대로: 카드 결정 POST /cards/{id}/decisions, 알림장 PATCH /daily-notes/{id}, 보내기 POST /daily-notes/send.
 * 보내기·승인은 선생님이 누를 때만 하고, 끝나면 대화에 온의 한 줄로 남긴다.
 */
function TaskSheet({ task, onClose, onDone }: { task: Task; onClose: () => void; onDone: (log: string) => void }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <div className="ask">
      <div className="scrim ask-fade" onClick={onClose} />
      <div className="sheet ask-up" role="dialog" aria-modal="true" aria-label={TITLE[task]} style={{ maxHeight: "86%", overflow: "auto", zIndex: 40 }}>
        <span className="grab" />
        <div className="sh"><h2>{TITLE[task]}</h2><button type="button" onClick={onClose} style={{ fontSize: 14, color: "var(--ink2)", minHeight: 44, padding: "0 4px" }}>닫기</button></div>
        {task === "notes" && <NotesPane onDone={(log, end) => { onDone(log); if (end) onClose(); }} />}
        {(task === "left" || task === "consult") && <CardsPane consult={task === "consult"} onDone={onDone} />}
        {task === "today" && <TodayPane />}
      </div>
    </div>
  );
}

const sm = { height: 40, fontSize: 14, borderRadius: 12, whiteSpace: "nowrap" as const };

function NotesPane({ onDone }: { onDone: (log: string, end?: boolean) => void }) {
  const { notes } = useToday();
  const kids = useKids();
  const cls = useClassId();
  const { today } = thisWeek();
  const qc = useQueryClient();
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [ask, setAsk] = useState(false);
  const name = (id: string) => kids.data?.find((k) => k.id === id)?.display_name ?? "아이";
  const all = notes.data ?? [];
  const check = all.filter((n) => n.status === "needs_check" && n.open_checks.length);
  const ready = all.filter((n) => n.status === "ready").length;
  const refresh = () => qc.invalidateQueries();
  const fix = async (n: Note) => {
    setBusy(n.id); setErr("");
    try {
      await api(`/api/v1/daily-notes/${n.id}`, { method: "PATCH", body: JSON.stringify({ version: n.version, resolved_checks: n.open_checks.map((x) => x.id), confirm: true }) });
      await refresh();
      onDone(`${name(n.child_id)} 알림장을 확인했어요.`);
    } catch { setErr("저장하지 못했어요. 다시 시도해 주세요."); } finally { setBusy(""); }
  };
  const send = async () => {
    setBusy("send"); setErr("");
    try {
      const r = await api<{ sent_count: number }>("/api/v1/daily-notes/send", { method: "POST", body: JSON.stringify({ classroom_id: cls, note_date: today }) });
      await refresh();
      setAsk(false);
      onDone(`알림장 ${r.sent_count}명을 보냈어요.`, true);
    } catch { setErr("보내지 못했어요. 다시 시도해 주세요."); } finally { setBusy(""); }
  };
  if (notes.isLoading) return <p className="fn">알림장을 불러오고 있어요…</p>;
  return (
    <>
      <p className="fn">{check.length ? `${check.length}명은 확인이 필요해요. 확인이 끝나면 아래에서 보낼 수 있어요.` : ready ? `${ready}명 알림장을 보낼 준비가 됐어요.` : "확인할 알림장이 없어요."}</p>
      {check.map((n) => {
        const c = n.open_checks[0];
        return (
          <section key={n.id} className="card in" style={{ gap: 8, background: "var(--fill)", boxShadow: "none" }}>
            <b style={{ fontSize: 15 }}>{name(n.child_id)}</b>
            <p style={{ fontSize: 14, lineHeight: 1.5 }}>{c.problem}</p>
            {c.sentence && <p style={{ fontSize: 14, lineHeight: 1.5, background: "var(--card)", borderRadius: 10, padding: "8px 10px" }}>{c.sentence}</p>}
            <div className="row" style={{ gap: 6 }}>
              <Link to="/teacher/notes/check" className="btn gray f1" style={{ ...sm, background: "var(--card)" }}>직접 고치기</Link>
              <button type="button" className="btn pri" style={{ ...sm, flex: 2 }} disabled={!!busy} onClick={() => fix(n)}>{busy === n.id ? "저장하고 있어요" : c.action ?? "확인했어요"}</button>
            </div>
          </section>
        );
      })}
      {ready > 0 && !check.length && (ask ? (
        <div className="card in" style={{ gap: 8, background: "var(--fill)", boxShadow: "none" }}>
          <p style={{ fontSize: 15, fontWeight: 700 }}>{ready}명에게 알림장을 보낼까요?</p>
          <p className="fn">보낸 뒤에는 보호자 앱에 바로 보여요.</p>
          <div className="row" style={{ gap: 6 }}>
            <button type="button" className="btn gray f1" style={{ ...sm, background: "var(--card)" }} onClick={() => setAsk(false)}>취소</button>
            <button type="button" className="btn pri" style={{ ...sm, flex: 2 }} disabled={!!busy} onClick={send}>{busy === "send" ? "보내고 있어요" : "보내기"}</button>
          </div>
        </div>
      ) : <button type="button" className="btn pri" style={{ height: 48 }} onClick={() => setAsk(true)}>알림장 {ready}명 보내기</button>)}
      {err && <p role="alert" className="fn" style={{ color: "#B3261E" }}>{err}</p>}
    </>
  );
}

function CardsPane({ consult, onDone }: { consult: boolean; onDone: (log: string) => void }) {
  const { cards } = useToday();
  const [open, setOpen] = useState<string | null>(null);
  const items = [...(cards.data ?? [])].filter((c) => !consult || isConsult(c)).sort((a, b) => Number(!!b.is_urgent) - Number(!!a.is_urgent));
  if (cards.isLoading) return <p className="fn">받은 글을 불러오고 있어요…</p>;
  if (!items.length) return <p className="fn">{consult ? "지금 확인할 상담 요청은 없어요." : "지금 확인할 글은 없어요."}</p>;
  return (
    <div className="list">
      {items.slice(0, 20).map((c) => {
        const on = open === c.id;
        return (
          <div key={c.id} style={{ borderTop: ".5px solid var(--sep)" }}>
            <button type="button" aria-expanded={on} onClick={() => setOpen(on ? null : c.id)} style={{ display: "flex", alignItems: "center", gap: 8, width: "100%", minHeight: 48, padding: "8px 0", textAlign: "left", fontSize: 15 }}>
              {c.is_urgent && <span style={{ background: "#FFE1E3", color: "#9B1C25", borderRadius: 999, padding: "1px 7px", fontSize: 11, fontWeight: 800, flex: "none" }}>긴급</span>}
              <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", fontWeight: on ? 700 : 500 }}>{who(c)} · {c.title}</span>
              <span style={{ display: "inline-flex", width: 10, color: "var(--ink3)", transform: on ? "rotate(-90deg)" : "rotate(90deg)", transition: "transform .2s ease-out" }}><Chev /></span>
            </button>
            {on && <CardBody c={c} onDone={(log) => { setOpen(null); onDone(log); }} />}
          </div>
        );
      })}
      {items.length > 20 && <Link to="/teacher/inbox" className="fn" style={{ padding: "12px 0", color: "var(--blue-ink)", fontWeight: 700 }}>나머지 {items.length - 20}건은 받은함에서 보기</Link>}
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
  if (!d) return <p className="fn" style={{ padding: "0 0 12px" }}>불러오지 못했어요. <Link to={`/teacher/inbox/${c.id}`} style={{ color: "var(--blue-ink)" }}>받은함에서 열기</Link></p>;
  const draft = d.card.draft?.text ?? "";
  const send = async () => {
    setBusy(true); setErr("");
    try {
      await api(`/api/v1/cards/${c.id}/decisions`, { method: "POST", body: JSON.stringify({ version: d.card.version, decision: edit !== null ? "edit_approve" : "approve", ...(edit !== null ? { edited_content: { text: edit } } : {}) }) });
      await qc.invalidateQueries();
      onDone(`${who(c)}${isConsult(c) ? " 상담" : ""} 답장을 보냈어요.`);
    } catch { setErr("보내지 못했어요. 받은함에서 다시 확인해 주세요."); } finally { setBusy(false); }
  };
  return (
    <div className="in" style={{ display: "flex", flexDirection: "column", gap: 8, padding: "0 0 14px" }}>
      {d.request?.body && <p style={{ fontSize: 14, lineHeight: 1.5, color: "var(--ink2)", background: "var(--fill)", borderRadius: 10, padding: "8px 10px" }}>{d.request.body}</p>}
      {draft ? (
        <>
          <p className="fn" style={{ color: "var(--lav)", fontWeight: 700 }}>AI 답장 초안</p>
          {edit === null ? <p style={{ fontSize: 15, lineHeight: 1.55 }}>{draft}</p> : <EditField label="답장" max={2000} value={edit} onChange={setEdit} />}
          {d.evidence?.length > 0 && <EvidenceChips items={d.evidence} />}
          <div className="row" style={{ gap: 6 }}>
            {edit === null
              ? <button type="button" className="btn gray f1" style={sm} onClick={() => setEdit(draft)}>고치기</button>
              : <button type="button" className="btn gray f1" style={sm} onClick={() => setEdit(null)}>취소</button>}
            <button type="button" className="btn pri" style={{ ...sm, flex: 2 }} disabled={busy || (edit !== null && !edit.trim())} onClick={send}>{busy ? "보내고 있어요" : edit !== null ? "고친 대로 보내기" : "이대로 보내기"}</button>
          </div>
        </>
      ) : (
        <>
          <p className="fn">{d.card.draft?.risk_reason ?? "AI가 초안을 쓰지 않은 글이에요. 받은함에서 직접 답해 주세요."}</p>
          <Link to={`/teacher/inbox/${c.id}`} className="btn pri" style={sm}>받은함에서 답하기</Link>
        </>
      )}
      {err && <p role="alert" className="fn" style={{ color: "#B3261E" }}>{err}</p>}
    </div>
  );
}

function TodayPane() {
  const { cal } = useToday();
  const items = cal.data ?? [];
  if (cal.isLoading) return <p className="fn">일정을 불러오고 있어요…</p>;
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
      <Link to="/teacher/calendar" className="btn gray" style={sm}>원 일정 전체 보기</Link>
    </>
  );
}
