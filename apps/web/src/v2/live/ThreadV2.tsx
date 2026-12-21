import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { Back, Chev } from "./Icons";
import { AiLine, EditField, EvidenceChips, Face, useKidPhotos, type Evidence } from "./media";

/**
 * 받은함 글 한 건(v2). 데이터는 카드 상세 API 그대로(card.draft.text·check_result·evidence·messages·timeline).
 * Gmail 답장 제안처럼: 맨 위 확인할 것 한 줄 → 보호자 글 → 답변 AI 초안 + 근거 칩 → [고치기][이대로 보내기]. AI 과정은 맨 아래 접기.
 * 보내기는 선생님이 눌러야만 간다(승인 대상은 자동 발송하지 않음).
 */
type Detail = {
  card: { id: string; status: string; version: number; summary: string; draft: { text?: string; risk_reason?: string }; check_result: { passed?: boolean; issues?: { field: string; problem: string }[] } | null };
  request: { type: string; child_name: string } | null;
  messages: { id: number; sender_type: string; body: string; created_at: string }[];
  evidence: Evidence[];
  timeline: { id: number; action: string; agent_name?: string | null; actor_type: string; created_at: string }[]; // API EventView
};
const KIND: Record<string, string> = { inquiry: "문의", consult: "상담", consultation: "상담", complaint: "민원" };
const STEP: Record<string, string> = { created: "보호자 글 받음", classified: "답변 AI가 종류를 나눔", drafted: "답변 AI가 원 자료로 초안 작성", checked: "답변 AI가 날짜·대상·출처 검사", approved: "선생님 승인", sent: "보호자에게 보냄" };
const hm = (iso?: string) => {
  const t = iso ? Date.parse(iso) : NaN;
  return Number.isNaN(t) ? "" : new Date(t + 9 * 3600_000).toISOString().slice(11, 16);
};

export default function ThreadV2() {
  const { cardId = "" } = useParams();
  const nav = useNavigate();
  const q = useQuery({ queryKey: ["v2-card", cardId], queryFn: () => api<Detail>(`/api/v1/cards/${cardId}`) });
  const photoOf = useKidPhotos();
  const [edit, setEdit] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const d = q.data;
  if (!d) return <header className="hd"><div className="f1"><Link to="/teacher/inbox" className="back"><Back />받은함</Link><h1>{q.isError ? "글을 열지 못했어요" : " "}</h1></div></header>;
  const child = d.request?.child_name ?? "";
  const draft = edit ?? d.card.draft.text ?? "";
  const issues = d.card.check_result?.issues ?? [];
  const send = async () => {
    await api(`/api/v1/cards/${cardId}/decisions`, { method: "POST", body: JSON.stringify({ version: d.card.version, decision: edit !== null ? "edit_approve" : "approve", ...(edit !== null ? { edited_content: { text: edit } } : {}) }) });
    setSent(true);
    setTimeout(() => nav("/teacher/inbox"), 1200);
  };
  return (
    <>
      <header className="hd">
        <div className="f1">
          <Link to="/teacher/inbox" className="back"><Back />받은함</Link>
          <h1>{child} · {KIND[d.request?.type ?? ""] ?? "문의"}</h1>
          <p className="sub">{d.card.summary}</p>
        </div>
      </header>
      <main className="main bb">
        {d.card.draft.risk_reason ? (
          <AiLine who="답변 AI" tone="warn">{d.card.draft.risk_reason}</AiLine>
        ) : issues.length ? (
          <AiLine who="답변 AI" tone="warn">{issues[0].problem}</AiLine>
        ) : (
          <AiLine who="답변 AI">원 자료로 초안을 썼어요. 검사에서 걸린 곳은 없어요.</AiLine>
        )}
        {d.messages.map((m) => (
          <div key={m.id} className="row" style={{ gap: 8, alignItems: "flex-start" }}>
            <Face name={child} photo={photoOf(child)} size={32} />
            <div className="col" style={{ gap: 4, maxWidth: "84%" }}>
              <div className="bub in">{m.body}</div>
              <span className="cap num">보호자 · {hm(m.created_at)}</span>
            </div>
          </div>
        ))}
        {(d.card.draft.text || edit !== null) && (
          <section className="card">
            <div className="sh"><h2 style={{ fontSize: 15 }}>답변 AI 초안</h2>{edit !== null && <span className="chip blue">고치는 중</span>}</div>
            {edit === null ? <p style={{ fontSize: 15, lineHeight: 1.6 }}>{draft}</p> : (
              <EditField label="답장" max={2000} value={edit} onChange={setEdit} />
            )}
            <EvidenceChips items={d.evidence} />
          </section>
        )}
        {!d.card.draft.text && edit === null && (
          <button type="button" className="btn" onClick={() => setEdit("")}>직접 답장 쓰기</button>
        )}
        <details className="card">
          <summary className="sh" style={{ listStyle: "none", cursor: "pointer" }}><h2 style={{ fontSize: 15, color: "var(--ink2)" }}>AI가 한 일 {d.timeline.length}</h2><span className="chev"><Chev /></span></summary>
          <div className="list">
            {d.timeline.map((t, i) => <div key={t.id ?? i} className="li" style={{ minHeight: 40 }}><span className="cap num" style={{ width: 44 }}>{hm(t.created_at)}</span><p className="m" style={{ color: "var(--ink)" }}>{STEP[t.action] ?? t.action}</p></div>)}
          </div>
        </details>
      </main>
      <div className="bbar">
        {sent ? <p className="why" style={{ color: "var(--ok)", fontWeight: 700 }}>보호자에게 보냈어요</p> : (
          <div className="row" style={{ gap: 8 }}>
            {edit === null && d.card.draft.text && <button type="button" className="btn gray" style={{ height: 50, flex: 1 }} onClick={() => setEdit(d.card.draft.text ?? "")}>고치기</button>}
            {edit !== null && <button type="button" className="btn gray" style={{ height: 50, flex: 1 }} onClick={() => setEdit(null)}>취소</button>}
            <button type="button" className={`b1${draft.trim() ? "" : " off"}`} style={{ flex: 2 }} disabled={!draft.trim()} onClick={send}>{edit !== null ? "고친 대로 보내기" : "이대로 보내기"}</button>
          </div>
        )}
      </div>
    </>
  );
}
