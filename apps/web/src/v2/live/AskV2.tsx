import { useEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import { Send } from "./Icons";
import { EvidenceChips, type Evidence } from "./media";
import { AskBrief } from "./AskBrief";

/**
 * AI에게 묻기(v2). 12/18 성주: 가운데 탭이 중심, 물어보면 알려 주는 방식. 첫 칩 "오늘 확인할 일"을 누르면
 * 각 AI가 준비해 둔 일을 순서 목록으로 답하고 거기서 바로 처리(AskBrief). 다른 질문은 팀 API /staff/ask.
 */
type Turn = { q: string; a?: string; evidence?: Evidence[]; conflict?: boolean; pending?: boolean; brief?: boolean };
/* 질문은 팀 API(POST /staff/ask → answer·evidence·conflict)로 보낸다. 목데이터는 같은 길로 팀 시드 문장을 돌려준다 */
const BRIEF = "오늘 확인할 일";
const CHIPS = [BRIEF, "다음 원 일정", "겨울방학 언제야?", "대체식은 어떻게 해?"];

export default function AskV2() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns.length]);
  const ask = async (q: string) => {
    const t = q.trim();
    if (!t) return;
    setText("");
    /* "오늘 확인할 일"은 서버에 묻지 않고, 각 AI가 준비해 둔 일을 순서 목록으로 답한다(AskBrief) */
    if (t === BRIEF) return setTurns((v) => [...v, { q: t, brief: true }]);
    setTurns((v) => [...v, { q: t, pending: true }]);
    try {
      const r = await api<{ answer: string; evidence: Evidence[]; conflict: boolean }>("/api/v1/staff/ask", { method: "POST", body: JSON.stringify({ question: t }) });
      setTurns((v) => v.map((x) => (x.q === t && x.pending ? { q: t, a: r.answer, evidence: r.evidence, conflict: r.conflict } : x)));
    } catch {
      setTurns((v) => v.map((x) => (x.q === t && x.pending ? { q: t, a: "답을 가져오지 못했어요. 다시 물어봐 주세요." } : x)));
    }
  };
  return (
    <>
      <header className="hd"><div className="f1"><h1>AI에게 묻기</h1><p className="sub num">원 자료에서 찾아 답해요</p></div><div className="acts" /></header>
      <main className="main" style={{ gap: 10, paddingBottom: 96 }}>
        <div className="chips">{CHIPS.map((k) => <button key={k} type="button" className="pill" onClick={() => ask(k)}>{k}</button>)}</div>
        {turns.map((t, i) => (
          <div key={i} className="col" style={{ gap: 10 }}>
            <div className="bub me" style={{ marginTop: i === 0 ? 6 : 0 }}>{t.q}</div>
            {t.brief ? <AskBrief /> : <div className="row" style={{ gap: 8, alignItems: "flex-start" }}>
              <img src="/v2/on.svg" alt="" style={{ width: 28, height: 28, marginTop: 2 }} />
              <div className="col" style={{ gap: 6, maxWidth: "86%" }}>
                {t.conflict && <span className="chip" style={{ alignSelf: "flex-start", background: "var(--lav-tint)", color: "var(--lav)" }}>자료끼리 날짜가 달라요</span>}
                <div className="bub ans" style={{ maxWidth: "100%" }}>{t.pending ? "원 자료에서 찾는 중이에요…" : t.a}</div>
                {t.evidence && <EvidenceChips items={t.evidence} />}
              </div>
            </div>}
          </div>
        ))}
        <div ref={end} />
      </main>
      <form className="bbar" onSubmit={(e) => { e.preventDefault(); ask(text); }}>
        <div className="inp" style={{ paddingRight: 6 }}>
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="무엇이든 물어보세요" aria-label="질문" style={{ flex: 1, minWidth: 0, background: "transparent", border: 0, outline: "none", font: "inherit", color: "var(--ink)" }} />
          <button type="submit" className={`go${text.trim() ? "" : " off"}`} aria-label="보내기"><Send /></button>
        </div>
      </form>
    </>
  );
}
