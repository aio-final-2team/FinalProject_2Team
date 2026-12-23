import { AGENT } from "@/domain/agentNames";
import { Link } from "react-router";
import { useQueries } from "@tanstack/react-query";
import { api } from "@/api/client";
import { monthRange, thisWeek, useClassId } from "./media";
import { useReviewList, type StaffReview } from "@/api/reviews";
import { SymbolMark } from "@/components/Brand";

/**
 * 홈 AI 현황(12/22 성주 가안 · AI별 상태판). AI마다 한 줄: 지금 상황 한 문장 + 상태 칩.
 * 준비됨 = AI가 해 둔 결과물(선생님이 확인하고 보냄), 기다려요 = AI가 멈추고 선생님 판단을 기다림(GET /staff/reviews),
 * 하는 중 = 서버가 진행 상태를 주는 것만(사진 정리), 끝남 = 할 일 없음. 정렬: 기다려요 → 준비됨 → 하는 중 → 끝남.
 * 색(12/22): 선생님이 할 일은 파랑(기다려요 = 채운 파랑, 준비됨 = 연한 파랑), AI가 일하는 중은 라벤더(AI 색), 끝남은 회색.
 * 숫자는 팀 API: 알림장 확인 필요(daily-notes status), 답장 초안(cards needs_review), 얼굴 확인·정리 중(class-photos), 일정 확인(calendar conflict).
 */
type Row = { who: string; line: string; wait: number; ready: number; working?: boolean; to: string };
const WAIT_OF: Record<StaffReview["kind"], string> = { reply_draft: AGENT.reply, needs_info: AGENT.reply, daily_note: AGENT.note, consult_slots: AGENT.schedule, consult_summary: "AI", director_report: "AI" };
const rank = (r: Row) => (r.wait ? 0 : r.ready ? 1 : r.working ? 2 : 3);

function Chip({ r }: { r: Row }) {
  /* 한 줄에 칩 하나: 가장 급한 상태만 */
  if (r.wait) return <span className="chip" style={{ background: "var(--blue-fill)", color: "#fff", flex: "none" }}>기다려요 {r.wait}</span>;
  if (r.ready) return <span className="chip blue" style={{ flex: "none" }}>준비됨 {r.ready}</span>;
  return <span className="chip ai" style={{ flex: "none" }}>하는 중</span>;
}

export function AgentSummary() {
  const cls = useClassId();
  const { today } = thisWeek();
  const month = monthRange(today);
  const [notes, cards, photos, cal] = useQueries({
    queries: [
      { queryKey: ["v2-sum-notes", cls, today], queryFn: () => api<{ items: { status: string }[] }>(`/api/v1/daily-notes?date=${today}&classroom_id=${cls}&size=100`).then((r) => r.items.filter((n) => n.status === "needs_check").length) },
      { queryKey: ["v2-sum-cards"], queryFn: () => api<{ items: { is_urgent?: boolean }[] }>("/api/v1/cards?filter=needs_review&kind=reply_draft&size=100").then((r) => r.items.filter((c) => !c.is_urgent).length) }, // 긴급은 홈 카드로 따로 세지 않음. 답장 초안(reply_draft)만 센다: 상담 시간·규칙 제안·원장 보고 카드는 답장이 아니다
      { queryKey: ["v2-sum-photos", cls, today], queryFn: () => api<{ items: { status: string }[]; review: { decision: string }[] }>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${today}`).then((r) => ({ faces: r.review.filter((x) => x.decision === "ambiguous").length, working: r.items.some((p) => p.status === "processing") })) },
      { queryKey: ["v2-sum-cal", month.from], queryFn: () => api<{ items: { conflict?: boolean; title: string }[] }>(`/api/v1/calendar?from=${month.from}&to=${month.to}`).then((r) => new Set(r.items.filter((e) => e.conflict).map((e) => e.title)).size) },
    ],
  });
  const reviews = useReviewList().data?.filter((r) => r.allowed_actions.length) ?? [];
  const wait = (who: string) => reviews.filter((r) => WAIT_OF[r.kind] === who).length;
  const n = { notes: notes.data ?? 0, cards: cards.data ?? 0, faces: photos.data?.faces ?? 0, cal: cal.data ?? 0 };
  const rows: Row[] = [
    { who: AGENT.reply, wait: wait(AGENT.reply), ready: n.cards, to: "/teacher/inbox",
      line: wait(AGENT.reply) ? "판단할 답장이 있어요" : n.cards ? `답장 초안 ${n.cards}개를 써 뒀어요` : "새로 쓸 답장이 없어요" },
    { who: AGENT.note, wait: wait(AGENT.note), ready: n.notes, to: "/teacher/notes/check",
      line: wait(AGENT.note) ? "판단할 알림장이 있어요" : n.notes ? `알림장 초안 ${n.notes}개를 써 뒀어요` : "확인할 알림장이 없어요" },
    { who: AGENT.photo, wait: 0, ready: n.faces, working: photos.data?.working, to: "/teacher/photos/faces",
      line: n.faces ? `이름 확인할 얼굴 ${n.faces}개` : photos.data?.working ? "사진을 아이별로 나누는 중" : "확인할 얼굴이 없어요" },
    { who: AGENT.schedule, wait: wait(AGENT.schedule), ready: n.cal, to: "/teacher/calendar",
      line: wait(AGENT.schedule) ? "판단할 상담 시간이 있어요" : n.cal ? `날짜 확인할 일정 ${n.cal}개` : "이번 달 일정에 겹치는 날이 없어요" },
    ...(wait("AI") ? [{ who: "그 밖의 확인", wait: wait("AI"), ready: 0, to: "/teacher/checks", line: "상담 요약·원장 보고 확인" }] : []),
  ].map((r) => (r.wait ? { ...r, to: "/teacher/checks" } : r)).sort((a, b) => rank(a) - rank(b));
  const waitAll = reviews.length;
  const readyAll = rows.reduce((a, r) => a + r.ready, 0);
  /* 12/22: 길이를 줄이려고 할 일 있는 AI만 한 줄씩, 할 일 없는 AI는 보이지 않는다(12/22 성주) */
  const busy = rows.filter((r) => r.wait || r.ready || r.working);
  return (
    <section className="card flush" aria-label="AI 현황" style={{ paddingBottom: 6 }}>
      <div className="row" style={{ gap: 8, padding: "12px 16px 4px" }}>
        <SymbolMark motion={waitAll ? "blink" : undefined} className="size-[22px] flex-none" />
        <h2 className="f1" style={{ fontFamily: "var(--disp)", fontSize: 16 }}>AI 현황</h2>
        <p className="fn num">{waitAll ? `기다려요 ${waitAll}` : ""}{waitAll && readyAll ? " · " : ""}{readyAll ? `준비됨 ${readyAll}` : ""}{!waitAll && !readyAll ? "지금 할 일 없어요" : ""}</p>
      </div>
      {busy.length > 0 && (
        <div className="list">
          {busy.map((r) => (
            <Link key={r.who} to={r.to} className="li" style={{ padding: "0 16px", minHeight: 44, gap: 10 }}>
              <b style={{ flex: "none", width: 98, fontSize: 14, whiteSpace: "nowrap" }}>{r.who}</b>
              <p className="m f1" style={{ minWidth: 0, margin: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", ...(r.wait ? { color: "var(--blue-ink)", fontWeight: 600 } : {}) }}>{r.line}</p>
              <Chip r={r} />
            </Link>
          ))}
        </div>
      )}
    </section>
  );
}

/**
 * 홈 맨 위 긴급 카드(12/18 성주: 긴급만 홈 카드, 자리는 작게, 남색 카드+분홍 칩).
 * 받은함 확인 필요 중 is_urgent만 한 줄씩. 내용은 받은함 글에 있고 여기는 입구만.
 */
export function UrgentCard() {
  const q = useQueries({ queries: [{ queryKey: ["v2-urgent"], queryFn: () => api<{ items: { id: string; is_urgent?: boolean; child_name: string | null; title: string }[] }>("/api/v1/cards?filter=needs_review&size=100").then((r) => r.items.filter((c) => c.is_urgent)) }] })[0];
  const items = q.data ?? [];
  if (!items.length) return null;
  return (
    <section aria-label="긴급" style={{ background: "var(--navy)", color: "#fff", borderRadius: 18, padding: 12, display: "flex", flexDirection: "column", gap: 8 }}>
      {items.map((c) => (
        <Link key={c.id} to={`/teacher/inbox/${c.id}`} style={{ display: "flex", alignItems: "center", gap: 10, padding: "10px 12px", borderRadius: 12, background: "rgba(255,255,255,.1)" }}>
          <span style={{ background: "#FF8086", color: "var(--navy)", borderRadius: 999, padding: "2px 9px", fontSize: 12, fontWeight: 800, flex: "none" }}>긴급</span>
          <span style={{ flex: 1, minWidth: 0, fontSize: 15, fontWeight: 700, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{[c.child_name, c.title].filter(Boolean).join(" · ")}</span>
          <svg width="8" height="14" viewBox="0 0 8 14" aria-hidden="true" style={{ flex: "none", opacity: 0.7 }}><path d="M1 1l6 6-6 6" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
        </Link>
      ))}
    </section>
  );
}
