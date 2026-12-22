import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { useReviewList } from "@/api/reviews";
import { reasonText } from "@/features/reviews/ReviewsPage";
import { useQuery } from "@tanstack/react-query";
import { ApiError, api } from "@/api/client";
import { Back, Chev } from "./Icons";
import { AiLine, EditField, EvidenceChips, Face, useKidPhotos, type Evidence } from "./media";

/**
 * 받은함 글 한 건(v2). 데이터는 카드 상세 API 그대로(card.draft.text·check_result·evidence·messages·timeline).
 * Gmail 답장 제안처럼: 맨 위 확인할 것 한 줄 → 보호자 글 → 답변 AI 초안 + 근거 칩 → [고치기][이대로 보내기]. AI 과정은 맨 아래 접기.
 * 보내기는 선생님이 눌러야만 간다(승인 대상은 자동 발송하지 않음).
 * 12/21: ?from=ai(받은함 AI 요청 탭에서 옴)면 뒤로 가기는 AI 요청, 맨 위 한 줄은 AI가 넘긴 이유. 검토 확인 버튼은 탭에만 둔다.
 * 12/21: 상담 시간 후보(parent_choices)가 있으면 답장 대신 시간을 골라 확정한다(POST /cards/{id}/bookings, 팀 받은함과 같은 동작).
 */
type Detail = {
  card: { id: string; kind?: string; status: string; version: number; summary: string; draft: { text?: string; risk_reason?: string }; check_result: { passed?: boolean; issues?: { field: string; problem: string }[] } | null };
  request: { type: string; child_name: string } | null;
  messages: { id: number; sender_type: string; body: string; created_at: string }[];
  evidence: Evidence[];
  parent_choices?: { slot_id: number; period: { start: string; end: string }; room: string }[];
  timeline: { id: number; action: string; agent_name?: string | null; actor_type: string; created_at: string }[]; // API EventView
};
const KIND: Record<string, string> = { inquiry: "문의", consult: "상담", consultation: "상담", complaint: "민원" };
const STEP: Record<string, string> = { created: "보호자 글 받음", classified: "답변 AI가 종류를 나눔", drafted: "답변 AI가 원 자료로 초안 작성", checked: "답변 AI가 날짜·대상·출처 검사", approved: "선생님 승인", sent: "보호자에게 보냄" };
const hm = (iso?: string) => {
  const t = iso ? Date.parse(iso) : NaN;
  return Number.isNaN(t) ? "" : new Date(t + 9 * 3600_000).toISOString().slice(11, 16);
};

const slotText = (start: string, end: string) => {
  const k = new Date(Date.parse(start) + 9 * 3600_000);
  return `${k.getUTCMonth() + 1}월 ${k.getUTCDate()}일 (${"일월화수목금토"[k.getUTCDay()]}) ${hm(start)}~${hm(end)}`;
};

export default function ThreadV2() {
  const { cardId = "" } = useParams();
  const nav = useNavigate();
  const q = useQuery({ queryKey: ["v2-card", cardId], queryFn: () => api<Detail>(`/api/v1/cards/${cardId}`) });
  const photoOf = useKidPhotos();
  const [edit, setEdit] = useState<string | null>(null);
  const [sent, setSent] = useState<string>();
  const [sendError, setSendError] = useState("");
  const [busy, setBusy] = useState(false);
  const [slot, setSlot] = useState<number>();
  const fromAi = useSearchParams()[0].get("from") === "ai";
  const back = fromAi ? { to: "/teacher/inbox?tab=ai", label: "AI 요청" } : { to: "/teacher/inbox", label: "받은함" };
  const review = useReviewList(fromAi ? undefined : false).data?.find((r) => r.target.card_id === cardId);
  const d = q.data;
  if (!d) return <header className="hd"><div className="f1"><Link to={back.to} className="back"><Back />{back.label}</Link><h1>{q.isError ? "글을 열지 못했어요" : " "}</h1></div></header>;
  const child = d.request?.child_name ?? "";
  const draft = edit ?? d.card.draft.text ?? "";
  const issues = d.card.check_result?.issues ?? [];
  const choices = d.parent_choices ?? [];
  const picked = slot ?? choices[0]?.slot_id;
  const done = (m: string) => { setSent(m); setTimeout(() => nav(back.to), 1200); };
  const send = async () => {
    if (busy) return;
    setBusy(true); setSendError("");
    try {
      await api(`/api/v1/cards/${cardId}/decisions`, { method: "POST", body: JSON.stringify({ version: d.card.version, decision: edit !== null ? "edit_approve" : "approve", ...(edit !== null ? { edited_content: { text: edit } } : {}) }) });
      done("보호자에게 보냈어요");
    } catch (error) {
      setSendError(error instanceof ApiError && error.status === 409
        ? "글이 바뀌었거나 수정 확인이 필요해요. 최신 내용을 다시 확인해 주세요."
        : error instanceof Error ? error.message : "보내지 못했어요. 다시 시도해 주세요.");
    } finally { setBusy(false); }
  };
  const book = async () => {
    if (busy || picked === undefined) return;
    setBusy(true); setSendError("");
    try {
      await api(`/api/v1/cards/${cardId}/bookings`, { method: "POST", body: JSON.stringify({ version: d.card.version, slot_id: picked }) });
      done("상담 시간을 확정했어요");
    } catch (error) {
      setSendError(error instanceof ApiError && error.status === 409
        ? "상담 시간 후보가 바뀌었어요. 최신 내용을 다시 확인해 주세요."
        : error instanceof Error ? error.message : "상담 시간을 확정하지 못했어요. 다시 시도해 주세요.");
    } finally { setBusy(false); }
  };
  return (
    <>
      <header className="hd">
        <div className="f1">
          <Link to={back.to} className="back"><Back />{back.label}</Link>
          <h1>{child} · {KIND[d.request?.type ?? ""] ?? "문의"}</h1>
          <p className="sub">{d.card.summary}</p>
        </div>
      </header>
      <main className="main bb">
        {review ? (
          <AiLine who="AI 요청" tone="warn">{reasonText(review.reason)}</AiLine>
        ) : choices.length ? (
          <AiLine who="스케줄 AI">보호자가 고른 시간이에요. 하나를 골라 확정해 주세요.</AiLine>
        ) : d.card.draft.risk_reason ? (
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
        {choices.length > 0 && (
          <section className="card flush" aria-label="보호자가 고른 시간">
            <div className="sh" style={{ padding: "14px 16px 4px" }}><h2 style={{ fontSize: 15 }}>보호자가 고른 시간</h2></div>
            <div className="list">
              {choices.map((c) => (
                <label key={c.slot_id} className="li" style={{ cursor: "pointer" }}>
                  <input type="radio" name="slot" checked={picked === c.slot_id} onChange={() => setSlot(c.slot_id)} style={{ width: 20, height: 20, accentColor: "var(--blue)" }} />
                  <div className="f1"><p className="t num">{slotText(c.period.start, c.period.end)}</p><p className="m">{c.room}</p></div>
                </label>
              ))}
            </div>
          </section>
        )}
        {!choices.length && (d.card.draft.text || edit !== null) && (
          <section className="card">
            <div className="sh"><h2 style={{ fontSize: 15 }}>답변 AI 초안</h2>{edit !== null && <span className="chip blue">고치는 중</span>}</div>
            {edit === null ? <p style={{ fontSize: 15, lineHeight: 1.6 }}>{draft}</p> : (
              <EditField label="답장" max={2000} value={edit} onChange={setEdit} />
            )}
            <EvidenceChips items={d.evidence} />
          </section>
        )}
        {!choices.length && !d.card.draft.text && edit === null && (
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
        {sendError && <p role="alert" className="why" style={{ color: "#B42318", fontWeight: 700 }}>{sendError}</p>}
        {sent ? <p className="why" style={{ color: "var(--ok)", fontWeight: 700 }}>{sent}</p> : choices.length ? (
          <button type="button" className={`b1${picked ? "" : " off"}`} disabled={!picked || busy} onClick={book}>{busy ? "확정 중이에요" : "이 시간으로 확정"}</button>
        ) : (
          <div className="row" style={{ gap: 8 }}>
            {edit === null && d.card.draft.text && <button type="button" className="btn gray" style={{ height: 50, flex: 1 }} disabled={busy} onClick={() => setEdit(d.card.draft.text ?? "")}>고치기</button>}
            {edit !== null && <button type="button" className="btn gray" style={{ height: 50, flex: 1 }} disabled={busy} onClick={() => setEdit(null)}>취소</button>}
            <button type="button" className={`b1${draft.trim() ? "" : " off"}`} style={{ flex: 2 }} disabled={!draft.trim() || busy} onClick={send}>{busy ? "보내는 중이에요" : edit !== null ? "고친 대로 보내기" : "이대로 보내기"}</button>
          </div>
        )}
      </div>
    </>
  );
}
