import { Fragment, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { useReviewList } from "@/api/reviews";
import { reasonText } from "@/features/reviews/ReviewsPage";
import { useQuery } from "@tanstack/react-query";
import { ApiError, api } from "@/api/client";
import { Back, Chev } from "./Icons";
import { EvidenceChips, type Evidence } from "./media";

/**
 * 받은함 글 한 건(v2). 데이터는 카드 상세 API 그대로(card.draft.text·check_result·evidence·messages·timeline).
 * 12/22 성주: 캔버스 V2T13 구성. 보호자 글(말풍선) → 온 줄(AI가 한 일 한 줄) → 답장 칸(AI 초안이 채워져 있고 누르면 바로 고침) + 근거 칩 → 처리 기록(접기) → [답 보내기].
 * 보내기는 선생님이 눌러야만 간다(승인 대상은 자동 발송하지 않음).
 * 12/21: ?from=ai(받은함 AI 요청 탭에서 옴)면 뒤로 가기는 AI 요청, 맨 위 한 줄은 AI가 넘긴 이유. 검토 확인 버튼은 탭에만 둔다.
 * 12/21: 상담 시간 후보(parent_choices)가 있으면 답장 대신 시간을 골라 확정한다(POST /cards/{id}/bookings, 팀 받은함과 같은 동작).
 */
type Detail = {
  card: { id: string; kind?: string; status: string; version: number; summary: string; draft: { text?: string; risk_reason?: string }; check_result: { passed?: boolean; issues?: { field: string; problem: string }[] } | null };
  request: { type: string; child_name: string } | null;
  messages: { id: number; sender_type: string; sender_role?: string | null; body: string; created_at: string }[];
  evidence: Evidence[];
  parent_choices?: { slot_id: number; period: { start: string; end: string }; room: string }[];
  timeline: { id: number; action: string; agent_name?: string | null; actor_type: string; created_at: string }[]; // API EventView
};
const KIND: Record<string, string> = { inquiry: "문의", consult: "상담", consultation: "상담", complaint: "민원" };
const STEP: Record<string, string> = { created: "보호자 글 받음", classified: "답변 AI가 종류를 나눔", drafted: "답변 AI가 원 자료로 초안 작성", checked: "답변 AI가 날짜·대상·출처 검사", approved: "선생님 승인", sent: "보호자에게 보냄" };
/** 답장 칸은 글 길이만큼 늘어난다(스크롤 대신 전부 보이게) */
const grow = (el: HTMLTextAreaElement | null) => { if (el) { el.style.height = "auto"; el.style.height = `${el.scrollHeight}px`; } };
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
  const [edit, setEdit] = useState<string | null>(null);
  const [sent, setSent] = useState<string>();
  const [sendError, setSendError] = useState("");
  const [busy, setBusy] = useState(false);
  const [slot, setSlot] = useState<number>();
  const [typing, setTyping] = useState(false);
  const fromAi = useSearchParams()[0].get("from") === "ai";
  const back = fromAi ? { to: "/teacher/inbox?tab=ai", label: "AI가 넘긴 것" } : { to: "/teacher/inbox", label: "받은함" };
  const review = useReviewList(fromAi ? undefined : false).data?.find((r) => r.target.card_id === cardId);
  const d = q.data;
  if (!d) return <header className="hd"><div className="f1"><Link to={back.to} className="back"><Back />{back.label}</Link><h1>{q.isError ? "글을 열지 못했어요" : " "}</h1></div></header>;
  const child = d.request?.child_name ?? "";
  const originalDraft = d.card.draft.text ?? "";
  const draft = edit ?? originalDraft;
  const changed = edit !== null && edit !== originalDraft;
  const issues = d.card.check_result?.issues ?? [];
  const choices = d.parent_choices ?? [];
  const picked = slot ?? choices[0]?.slot_id;
  const done = (m: string) => { setSent(m); setTimeout(() => nav(back.to), 1200); };
  const send = async () => {
    if (busy) return;
    setBusy(true); setSendError("");
    try {
      await api(`/api/v1/cards/${cardId}/decisions`, { method: "POST", body: JSON.stringify({ version: d.card.version, decision: changed ? "edit_approve" : "approve", ...(changed ? { edited_content: { text: draft } } : {}) }) });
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
  /* 온 줄: AI가 한 일 한 줄(맨 위 확인할 것 라벨은 붙이지 않는다, 12/21) */
  const line: [string, string, boolean] = review ? ["AI", reasonText(review.reason), true]
    : choices.length ? ["스케줄 AI", "보호자가 고른 시간이에요. 하나를 골라 확정해 주세요.", false]
    : d.card.draft.risk_reason ? ["답변 AI", d.card.draft.risk_reason, true]
    : issues.length ? ["답변 AI", issues[0].problem, true]
    : originalDraft ? ["답변 AI", "원 자료에서 답을 찾아 초안을 썼어요.", false]
    : ["답변 AI", "원 자료에서 답을 찾지 못했어요. 직접 답장을 써 주세요.", true];
  const first = d.messages[0]?.created_at;
  return (
    <>
      <header className="hd sm">
        <div className="f1">
          <Link to={back.to} className="back"><Back />{back.label}</Link>
          <h1>{child ? `${child} · ` : ""}{KIND[d.request?.type ?? ""] ?? "문의"}</h1>
          <p className="sub num">보호자{first ? ` · ${hm(first)}` : ""}</p>
        </div>
      </header>
      <main className="main bb" style={{ gap: 10 }}>
        {d.messages.map((m) => {
          const parent = m.sender_role === "parent";
          return (
            <Fragment key={m.id}>
              <div className={`bub ${parent ? "in" : "me"}`} style={{ whiteSpace: "pre-wrap" }}>{m.body}</div>
              <p className="meta num" style={{ marginTop: -4, alignSelf: parent ? "flex-start" : "flex-end" }}>{parent ? `${child ? `${child} ` : ""}보호자` : m.sender_role ? "선생님" : "AI"} · {hm(m.created_at)}</p>
            </Fragment>
          );
        })}
        <p className="ai"><img src="/v2/on.svg" alt="" /><span><b>{line[0]}</b> <span className="to">→ 선생님</span><br /><span style={line[2] ? { color: "var(--lav)", fontWeight: 600 } : undefined}>{line[1]}</span></span></p>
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
        {!choices.length && (
          <section className="card" aria-label="보호자에게 보낼 답장" style={{ gap: 8, boxShadow: `inset 0 0 0 ${typing ? "2px var(--blue)" : "1.5px var(--lav)"}, var(--shadow)` }}>
            <div className="sh">
              <p className="cap s-ai" style={{ fontSize: 13 }}>{originalDraft ? "AI 초안 · 눌러서 바로 고칠 수 있어요" : "답장 쓰기"}</p>
              {changed && <button type="button" className="cap" style={{ color: "var(--blue)", fontWeight: 700, background: "none", border: 0, padding: "4px 0", cursor: "pointer" }} onClick={() => setEdit(null)}>처음 초안으로</button>}
            </div>
            <textarea
              aria-label="답장 내용"
              maxLength={2000}
              rows={2}
              value={draft}
              placeholder="보호자에게 보낼 답장을 적어 주세요"
              ref={grow}
              onFocus={() => setTyping(true)}
              onBlur={() => setTyping(false)}
              onChange={(e) => { setEdit(e.target.value); grow(e.target); }}
              style={{ width: "100%", border: 0, outline: "none", resize: "none", overflow: "hidden", background: "transparent", color: "var(--ink)", font: "inherit", fontSize: 16, lineHeight: 1.65, padding: 0 }}
            />
            <EvidenceChips items={d.evidence} />
          </section>
        )}
        {d.timeline.length > 0 && (
          <details style={{ marginTop: 2 }}>
            <summary className="fn" style={{ listStyle: "none", cursor: "pointer", display: "inline-flex", alignItems: "center", gap: 2, minHeight: 32, fontWeight: 600 }}>처리 기록 {d.timeline.length}<span className="chev" style={{ display: "inline-flex" }}><Chev /></span></summary>
            <div className="card flush list" style={{ marginTop: 6 }}>
              {d.timeline.map((t, i) => <div key={t.id ?? i} className="li" style={{ minHeight: 40 }}><span className="cap num" style={{ width: 44 }}>{hm(t.created_at)}</span><p className="m" style={{ color: "var(--ink)" }}>{STEP[t.action] ?? t.action}</p></div>)}
            </div>
          </details>
        )}
      </main>
      <div className="bbar">
        {sendError && <p role="alert" className="why" style={{ color: "#B42318", fontWeight: 700 }}>{sendError}</p>}
        {sent ? <p className="why" style={{ color: "var(--ok)", fontWeight: 700 }}>{sent}</p> : choices.length ? (
          <button type="button" className={`b1${picked ? "" : " off"}`} disabled={!picked || busy} onClick={book}>{busy ? "확정 중이에요" : "이 시간으로 확정"}</button>
        ) : (
          <button type="button" className={`b1${draft.trim() ? "" : " off"}`} disabled={!draft.trim() || busy} onClick={send}>{busy ? "보내는 중이에요" : changed ? "고친 대로 보내기" : "답 보내기"}</button>
        )}
      </div>
    </>
  );
}

