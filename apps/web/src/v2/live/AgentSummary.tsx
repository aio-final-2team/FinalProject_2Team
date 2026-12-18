import { Link } from "react-router";
import { useQueries } from "@tanstack/react-query";
import { api } from "@/api/client";
import { thisWeek, useClassId } from "./media";

/**
 * 홈 맨 위 "AI가 준비해 둔 것" 한 줄(애플 오늘 요약처럼 묶음). 숫자와 바로가기만 두고 내용은 각 화면에만 둔다(중복 빼기).
 * 숫자는 팀 API: 알림장 확인 필요(daily-notes status), 답장 초안(cards counts.needs_review), 얼굴 확인(class-photos review), 일정 확인(calendar conflict).
 */
export function AgentSummary() {
  const cls = useClassId();
  const { today } = thisWeek();
  const month = { from: `${today.slice(0, 8)}01`, to: `${today.slice(0, 8)}31` };
  const [notes, cards, photos, cal] = useQueries({
    queries: [
      { queryKey: ["v2-sum-notes", cls, today], queryFn: () => api<{ items: { status: string }[] }>(`/api/v1/daily-notes?date=${today}&classroom_id=${cls}&size=100`).then((r) => r.items.filter((n) => n.status === "needs_check").length) },
      { queryKey: ["v2-sum-cards"], queryFn: () => api<{ items: { is_urgent?: boolean }[] }>("/api/v1/cards?filter=needs_review&size=100").then((r) => r.items.filter((c) => !c.is_urgent).length) }, // 긴급은 홈 카드로 따로 세지 않음
      { queryKey: ["v2-sum-photos", cls, today], queryFn: () => api<{ review: { decision: string }[] }>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${today}`).then((r) => r.review.filter((x) => x.decision === "ambiguous").length) },
      { queryKey: ["v2-sum-cal", month.from], queryFn: () => api<{ items: { conflict?: boolean; title: string }[] }>(`/api/v1/calendar?from=${month.from}&to=${month.to}`).then((r) => new Set(r.items.filter((e) => e.conflict).map((e) => e.title)).size) },
    ],
  });
  const rows = [
    { n: notes.data ?? 0, who: "알림장 AI", what: "확인할 알림장", to: "/teacher/notes/check" },
    { n: cards.data ?? 0, who: "답변 AI", what: "답장 초안", to: "/teacher/inbox" },
    { n: photos.data ?? 0, who: "사진 AI", what: "얼굴 확인", to: "/teacher/photos/faces" },
    { n: cal.data ?? 0, who: "스케줄 AI", what: "날짜 확인할 일정", to: "/teacher/calendar" },
  ].filter((r) => r.n > 0);
  if (!rows.length) return null;
  return (
    <section className="card" aria-label="AI가 준비해 둔 것" style={{ gap: 10 }}>
      <div className="row" style={{ gap: 8 }}><img src="/v2/on.svg" alt="" style={{ width: 22, height: 22 }} /><h2 style={{ fontFamily: "var(--disp)", fontSize: 16 }}>AI가 준비해 둔 것</h2></div>
      <div style={{ display: "grid", gridTemplateColumns: `repeat(${rows.length}, 1fr)`, gap: 6 }}>
        {rows.map((r) => (
          <Link key={r.to} to={r.to} style={{ display: "flex", flexDirection: "column", gap: 2, padding: "10px 8px", borderRadius: 12, background: "var(--fill)", textAlign: "center" }} aria-label={`${r.who} ${r.what} ${r.n}`}>
            <b className="num" style={{ fontSize: 20, color: "var(--blue)" }}>{r.n}</b>
            <span style={{ fontSize: 12, lineHeight: 1.3, color: "var(--ink2)" }}>{r.what}</span>
          </Link>
        ))}
      </div>
    </section>
  );
}

/**
 * 홈 맨 위 긴급 카드(12/18 성주: 긴급만 홈 카드, 자리는 작게, 남색 카드+분홍 칩).
 * 받은함 확인 필요 중 is_urgent만 한 줄씩. 내용은 받은함 글에 있고 여기는 입구만.
 */
export function UrgentCard() {
  const q = useQueries({ queries: [{ queryKey: ["v2-urgent"], queryFn: () => api<{ items: { id: string; is_urgent?: boolean; child_name: string; title: string }[] }>("/api/v1/cards?filter=needs_review&size=100").then((r) => r.items.filter((c) => c.is_urgent)) }] })[0];
  const items = q.data ?? [];
  if (!items.length) return null;
  return (
    <section aria-label="긴급" style={{ background: "var(--navy)", color: "#fff", borderRadius: 18, padding: 12, display: "flex", flexDirection: "column", gap: 8 }}>
      {items.map((c) => (
        <Link key={c.id} to={`/teacher/inbox/${c.id}`} style={{ display: "flex", alignItems: "center", gap: 10, padding: "10px 12px", borderRadius: 12, background: "rgba(255,255,255,.1)" }}>
          <span style={{ background: "#FF8086", color: "var(--navy)", borderRadius: 999, padding: "2px 9px", fontSize: 12, fontWeight: 800, flex: "none" }}>긴급</span>
          <span style={{ flex: 1, minWidth: 0, fontSize: 15, fontWeight: 700, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.child_name} · {c.title}</span>
          <svg width="8" height="14" viewBox="0 0 8 14" aria-hidden="true" style={{ flex: "none", opacity: 0.7 }}><path d="M1 1l6 6-6 6" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
        </Link>
      ))}
    </section>
  );
}
