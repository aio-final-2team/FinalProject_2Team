import { AGENT } from "@/domain/agentNames";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { useQueries } from "@tanstack/react-query";
import { api } from "@/api/client";
import { monthRange, thisWeek, useClassId } from "./media";
import { useReviewList, type StaffReview } from "@/api/reviews";

/**
 * 홈 AI 현황(12/22 성주 가안 · AI별 상태판). AI마다 한 줄: 지금 상황 한 문장 + 상태 칩.
 * 준비됨 = AI가 해 둔 결과물(선생님이 확인하고 보냄), 기다려요 = AI가 멈추고 선생님 판단을 기다림(GET /staff/reviews),
 * 하는 중 = 서버가 진행 상태를 주는 것만(사진 정리), 끝남 = 할 일 없음. 정렬: 기다려요 → 준비됨 → 하는 중 → 끝남.
 * 색(12/22): 선생님이 할 일은 파랑(기다려요 = 채운 파랑, 준비됨 = 연한 파랑), AI가 일하는 중은 라벤더(AI 색), 끝남은 회색.
 * 숫자는 팀 API: 알림장 확인 필요(daily-notes status), 답장 초안(cards needs_review), 얼굴 확인·정리 중(class-photos), 일정 확인(calendar conflict).
 */
type Row = { who: string; place: string; line: string; wait: number; ready: number; working?: boolean; to: string };
const WAIT_OF: Record<StaffReview["kind"], string> = { reply_draft: AGENT.reply, needs_info: AGENT.reply, daily_note: AGENT.note, consult_slots: AGENT.schedule, consult_summary: "AI", director_report: "AI" };
const rank = (r: Row) => (r.wait ? 0 : r.ready ? 1 : r.working ? 2 : 3);

/* 12/23 성주: 배지는 숫자만. 선생님이 정할 일은 채운 파랑, AI가 해 둔 일은 연한 파랑. 숫자가 바뀌면 위로 넘어간다(key로 다시 그림) */
function Count({ r }: { r: Row }) {
  const n = r.wait || r.ready;
  if (!n) return null;
  return <span className={`acount${r.wait ? " f" : ""}`} aria-label={r.wait ? `정해 주실 일 ${n}개` : `해 둔 일 ${n}개`}><span key={n} className="num">{n}</span></span>;
}
/* 몇 초 전에 다시 읽었는지. 30초마다 다시 읽고, 화면으로 돌아오면 바로 읽는다(react-query 기본) */
function useAgo(at: number) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 5000); return () => clearInterval(t); }, []);
  if (!at) return "";
  const s = Math.max(0, Math.round((now - at) / 1000));
  return s < 10 ? "방금 확인" : s < 60 ? `${s}초 전 확인` : `${Math.round(s / 60)}분 전 확인`;
}
/* 숫자가 늘어난 줄만 한 번 스치게 */
function useGrew(rows: Row[]) {
  const prev = useRef<Record<string, number>>({});
  const grew = new Set<string>();
  for (const r of rows) { const n = r.wait + r.ready; if (prev.current[r.who] !== undefined && n > prev.current[r.who]) grew.add(r.who); }
  useEffect(() => { prev.current = Object.fromEntries(rows.map((r) => [r.who, r.wait + r.ready])); });
  return grew;
}

/* 12/23 성주: 홈은 유치온 한 목소리. 실시간 느낌: 유치온이 할 일 줄을 차례로 훑어본다(한 줄씩 옅게 밝아짐) */
function useScan(n: number) {
  const [i, setI] = useState(0);
  useEffect(() => { if (n < 2) return; const t = setInterval(() => setI((v) => v + 1), 2400); return () => clearInterval(t); }, [n]);
  return n ? i % n : -1;
}

export function AgentSummary() {
  const cls = useClassId();
  const { today } = thisWeek();
  const month = monthRange(today);
  const [notes, cards, photos, cal, judge] = useQueries({
    queries: [
      { enabled: !!cls, refetchInterval: 30_000, queryKey: ["v2-sum-notes", cls, today], queryFn: () => api<{ items: { status: string }[] }>(`/api/v1/daily-notes?date=${today}&classroom_id=${cls}&size=100`).then((r) => r.items.filter((n) => n.status === "needs_check").length) },
      { refetchInterval: 30_000, queryKey: ["v2-sum-cards"], queryFn: () => api<{ items: { is_urgent?: boolean }[] }>("/api/v1/cards?filter=needs_review&kind=reply_draft&size=100").then((r) => r.items.filter((c) => !c.is_urgent).length) }, // 긴급은 홈 카드로 따로 세지 않음. 답장 초안(reply_draft)만 센다: 상담 시간·규칙 제안·원장 보고 카드는 답장이 아니다
      { enabled: !!cls, refetchInterval: 30_000, queryKey: ["v2-sum-photos", cls, today], queryFn: () => api<{ items: { status: string }[]; review: { decision: string }[] }>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${today}`).then((r) => ({ faces: r.review.filter((x) => x.decision === "ambiguous").length, working: r.items.some((p) => p.status === "processing") })) },
      { refetchInterval: 30_000, queryKey: ["v2-sum-cal", month.from], queryFn: () => api<{ items: { conflict?: boolean; title: string }[] }>(`/api/v1/calendar?from=${month.from}&to=${month.to}`).then((r) => new Set(r.items.filter((e) => e.conflict).map((e) => e.title)).size) },
      /* 12/23: 긴급인지 정할 글(서버 filter=uncertain)은 슈퍼바이저가 선생님께 묻는 일 → 유치온 AI 줄 */
      { refetchInterval: 30_000, queryKey: ["v2-inbox", "uncertain"], queryFn: () => api<{ total: number; items: { kind: string; request_type: string | null }[] }>("/api/v1/cards?filter=uncertain&size=50") },
    ],
  });
  const reviews = useReviewList().data?.filter((r) => r.allowed_actions.length) ?? [];
  const wait = (who: string) => reviews.filter((r) => WAIT_OF[r.kind] === who).length;
  const n = { notes: notes.data ?? 0, cards: cards.data ?? 0, faces: photos.data?.faces ?? 0, cal: cal.data ?? 0, /* 긴급인지 정하는 일은 문의·민원만(서버 RECLASSIFY_TYPES). 판단 필요 상담은 스케줄 줄의 확인으로 세고, 원장님께 올린 글은 원장님이 정한다 */
    judge: (judge.data?.items ?? []).filter((c) => c.kind !== "director_report" && ["inquiry", "complaint"].includes(c.request_type ?? "")).length };
  /* 12/23 성주: 문장은 상태 한 문장, 숫자는 배지에만. 슈퍼바이저는 선생님 화면에서 "유치온 AI" */
  const rows: Row[] = [
    { who: "유치온 AI", place: "긴급 확인", wait: n.judge, ready: 0, to: "/teacher/inbox", line: "긴급인지 정해 주실 글이 있어요" },
    /* 아래 메뉴의 받은함 숫자는 선생님 차례 글 모두, 여기는 답장 초안만 센다. 이름이 같으면 숫자가 틀린 것처럼 보인다(12/25) */
    { who: AGENT.reply, place: wait(AGENT.reply) ? "답장" : "답장 초안", wait: wait(AGENT.reply), ready: n.cards, to: "/teacher/inbox",
      line: wait(AGENT.reply) ? "판단할 답장이 있어요" : n.cards ? "확인하고 보내 주세요" : "새로 쓸 답장이 없어요" },
    { who: AGENT.note, place: "알림장", wait: wait(AGENT.note), ready: n.notes, to: "/teacher/notes/check",
      line: wait(AGENT.note) ? "판단할 초안이 있어요" : n.notes ? "알림장 초안을 써 뒀어요" : "확인할 알림장이 없어요" },
    { who: AGENT.photo, place: "사진", wait: 0, ready: n.faces, working: photos.data?.working, to: "/teacher/photos/faces",
      line: n.faces ? "이름 확인할 얼굴이 있어요" : photos.data?.working ? "사진을 아이별로 나누는 중" : "확인할 얼굴이 없어요" },
    { who: AGENT.schedule, place: "일정", wait: wait(AGENT.schedule), ready: n.cal, to: "/teacher/calendar",
      line: wait(AGENT.schedule) ? "판단할 상담 시간이 있어요" : n.cal ? "날짜 확인할 일정이 있어요" : "이번 달 일정에 겹치는 날이 없어요" },
    ...(wait("AI") ? [{ who: "그 밖의 확인", place: "확인", wait: wait("AI"), ready: 0, to: "/teacher/checks", line: "상담 요약·원장 보고 확인" }] : []),
  ].map((r) => (r.wait && r.who !== "유치온 AI" ? { ...r, to: "/teacher/checks" } : r)).sort((a, b) => rank(a) - rank(b));
  const waitAll = reviews.length + n.judge;
  const ago = useAgo(Math.max(notes.dataUpdatedAt, cards.dataUpdatedAt, photos.dataUpdatedAt, cal.dataUpdatedAt, judge.dataUpdatedAt));
  const grew = useGrew(rows);
  const fetching = [notes, cards, photos, cal, judge].some((q) => q.isFetching);
  /* 12/22: 길이를 줄이려고 할 일 있는 AI만 한 줄씩, 할 일 없는 AI는 보이지 않는다(12/22 성주) */
  const busy = rows.filter((r) => r.wait || r.ready || r.working);
  const scan = useScan(busy.length);
  return (
    <section className="card flush" aria-label="AI 현황">
      <div className="row" style={{ gap: 8, padding: "12px 16px 4px", alignItems: "center" }}>
        <img src="/v2/on.svg" alt="" className={`onlive${fetching || waitAll ? " on" : ""}`} style={{ width: 24, height: 24, flex: "none" }} />
        <h2 className="f1" style={{ fontFamily: "var(--disp)", fontSize: 16 }}>유치온</h2>
        <p className="fn num livetag" aria-live="polite"><i className={`ldot${fetching ? " spin" : ""}`} aria-hidden="true" />{fetching ? "확인하는 중" : ago || "지켜보는 중"}</p>
      </div>
      {busy.length > 0 && (
        <div className="list">
          {busy.map((r, k) => (
            <Link key={r.who} to={r.to} className={`li arow${grew.has(r.who) ? " sweep" : ""}${k === scan ? " scan" : ""}`} style={{ minHeight: 44, gap: 10 }}>
              <b className="cap" style={{ flex: "none", width: 56, fontSize: 13, fontWeight: 700, color: "var(--ink2)", whiteSpace: "nowrap" }}>{r.place}</b>
              <p className="m f1" style={{ minWidth: 0, margin: "8px 0", overflow: "hidden", display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", lineHeight: 1.4, ...(r.wait ? { color: "var(--blue-ink)", fontWeight: 600 } : {}) }}>
                {r.line}{r.working && !r.ready && <span className="dots" aria-hidden="true"><i /><i /><i /></span>}
              </p>
              <Count r={r} />
              {r.working && !r.ready && <span className="flow" aria-hidden="true" />}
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
