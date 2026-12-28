import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { useQueries } from "@tanstack/react-query";
import { api } from "@/api/client";
import { monthRange, thisWeek, useClassId } from "./media";
import { useReviewList, type StaffReview } from "@/api/reviews";
import { useAiAnswered } from "@/api/requests";
import { fetchNotes } from "@/api/notes";
import { LoadFailLine } from "./OnState";

const allCards = async <T extends { id: string }>(path: string) => {
  const first = await api<{ items: T[]; total: number }>(`${path}&page=1`);
  const items = [...first.items];
  for (let page = 2; items.length < first.total; page++) {
    const next = await api<{ items: T[]; total: number }>(`${path}&page=${page}`);
    if (!next.items.length) throw new Error("받은 글을 모두 불러오지 못했어요.");
    items.push(...next.items);
  }
  return { ...first, items: [...new Map(items.map((item) => [item.id, item])).values()] };
};

/**
 * 홈 AI 현황(12/24 팀 투표 뒤 성주: B 큰 숫자 + C 세 칸 섞기, 색은 파랑 하나로 톤온톤).
 * 세 칸 = 정해 주세요(AI가 멈추고 선생님을 기다림) · 보내기만(다 써 둔 것) · AI가 끝냄. 고른 칸이 커지고 아래에는 그 칸의 일만 보인다.
 * 큰 숫자는 아래 줄 끝 숫자의 합이다(일의 가짓수로 세면 답장이 12개 밀려도 1로 보인다).
 */
type Tab = "ask" | "send" | "done";
type Row = { key: string; tab: Tab; place: string; line: string; n: number; to: string };
const TABS: [Tab, string][] = [["ask", "정해 주세요"], ["send", "보내기만"], ["done", "AI가 끝냄"]];

/* AI가 넘긴 일(staff/reviews)은 종류(kind)가 같은 needs_info라도 무슨 일(work_type)인지가 다르다. 하원·투약 확인을 답장으로 세지 않는다 */
const placeOf = (r: StaffReview) => {
  const w = r.target.work_type;
  if (w === "pickup" || w === "medication") return "care";
  if (w === "photo") return "photo";
  if (r.kind === "daily_note" || w === "daily_note") return "note";
  if (r.kind === "consult_slots") return "cal";
  if (r.kind === "consult_summary" || r.kind === "director_report" || w === "event_check" || w === "correction" || w === "consult_prep" || w === "consult_summary") return "etc";
  return "reply";
};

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
  for (const r of rows) if (prev.current[r.key] !== undefined && r.n > prev.current[r.key]) grew.add(r.key);
  useEffect(() => { prev.current = Object.fromEntries(rows.map((r) => [r.key, r.n])); });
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
  const qs = useQueries({
    queries: [
      { enabled: !!cls, refetchInterval: 30_000, queryKey: ["v2-sum-notes", cls, today], queryFn: () => fetchNotes(cls, today).then((items) => { const of = (f: (n: typeof items[number]) => boolean) => items.filter(f).length; return { check: of((n) => n.status !== "ready" && n.status !== "sent"), left: of((n) => n.status !== "sent"), sent: of((n) => n.status === "sent") }; }) },
      { refetchInterval: 30_000, queryKey: ["v2-sum-cards"], queryFn: () => allCards<{ id: string; is_urgent?: boolean }>("/api/v1/cards?filter=needs_review&kind=reply_draft&size=100").then((r) => r.items.filter((c) => !c.is_urgent).map((c) => c.id)) }, // 긴급은 홈 카드로 따로 세지 않음. 답장 초안(reply_draft)만 센다
      { enabled: !!cls, refetchInterval: 30_000, queryKey: ["v2-sum-photos", cls, today], queryFn: () => api<{ items: { status: string }[]; review: { decision: string }[] }>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${today}`).then((r) => ({ faces: r.review.filter((x) => x.decision === "ambiguous").length, working: r.items.some((p) => p.status === "processing"), sorted: r.items.filter((p) => p.status === "ready" || p.status === "published").length })) },
      { refetchInterval: 30_000, queryKey: ["v2-sum-cal", month.from], queryFn: () => api<{ items: { conflict?: boolean; title: string }[] }>(`/api/v1/calendar?from=${month.from}&to=${month.to}`).then((r) => new Set(r.items.filter((e) => e.conflict).map((e) => e.title)).size) },
      /* 12/23: 긴급인지 정할 글(서버 filter=uncertain)은 슈퍼바이저가 선생님께 묻는 일 */
      { refetchInterval: 30_000, queryKey: ["v2-inbox", "uncertain"], queryFn: () => allCards<{ id: string; kind: string; request_type: string | null }>("/api/v1/cards?filter=uncertain&size=100") },
    ],
  });
  const [notes, cards, photos, cal, judge] = qs;
  const review = useReviewList();
  const answered = useAiAnswered(true);
  const reviews = review.data?.filter((r) => r.allowed_actions.length) ?? [];
  const wait = (p: string) => reviews.filter((r) => placeOf(r) === p).length;
  const held = new Set(reviews.map((r) => r.target.card_id)); /* AI가 확인을 부탁한 글은 '정해 주세요'에서만 센다 */
  /* 긴급인지 정하는 일은 문의·민원만(서버 RECLASSIFY_TYPES). 판단 필요 상담은 일정 줄의 확인으로 세고, 원장님께 올린 글은 원장님이 정한다 */
  const judges = (judge.data?.items ?? []).filter((c) => c.kind !== "director_report" && ["inquiry", "complaint"].includes(c.request_type ?? "")).length;
  const note = notes.data, faces = photos.data?.faces ?? 0, clash = cal.data ?? 0;
  const rows = ([
    { key: "judge", tab: "ask", place: "긴급 확인", n: judges, to: "/teacher/inbox", line: "긴급인지 정해 주실 글이 있어요" },
    { key: "care", tab: "ask", place: "케어", n: wait("care"), to: "/teacher/care", line: "확인할 하원·투약 요청이 있어요" },
    { key: "reply", tab: "ask", place: "답장", n: wait("reply"), to: "/teacher/checks", line: "판단할 답장이 있어요" },
    { key: "note", tab: "ask", place: "알림장", n: Math.max(note?.check ?? 0, wait("note")), to: note?.check ? "/teacher/notes/check" : "/teacher/checks", line: note?.sent && !note.left ? "보낸 알림장 정정 후보를 확인해 주세요" : "확인할 알림장이 있어요" },
    { key: "photo", tab: "ask", place: "사진", n: Math.max(faces, wait("photo")), to: faces ? "/teacher/photos/faces" : "/teacher/checks", line: "이름 확인할 얼굴이 있어요" },
    { key: "consult", tab: "ask", place: "상담", n: wait("cal"), to: "/teacher/checks", line: "판단할 상담 시간이 있어요" },
    { key: "cal", tab: "ask", place: "일정", n: clash, to: "/teacher/calendar", line: "날짜 확인할 일정이 있어요" },
    { key: "etc", tab: "ask", place: "확인", n: wait("etc"), to: "/teacher/checks", line: "살펴봐 주실 일이 있어요" },
    /* 선생님이 모든 초안을 확인한 뒤에만 반 전체를 보낼 수 있다 */
    { key: "note-send", tab: "send", place: "알림장", n: note && !note.check ? note.left : 0, to: "/teacher/notes/check", line: "초안을 모두 확인했어요" },
    { key: "draft", tab: "send", place: "답장", n: (cards.data ?? []).filter((id) => !held.has(id)).length, to: "/teacher/inbox", line: "읽어 보고 보내 주세요" },
    { key: "photo-done", tab: "done", place: "사진", n: photos.data?.sorted ?? 0, to: "/teacher/photos", line: "오늘 사진을 정리했어요" },
    { key: "answered", tab: "done", place: "안내", n: answered.data?.length ?? 0, to: "/teacher/inbox", line: "권한 밖 문의에 바로 안내했어요" },
  ] as Row[]).filter((r) => r.n > 0);
  const [pick, setPick] = useState<Tab | null>(null);
  const of = (t: Tab) => rows.filter((r) => r.tab === t);
  /* 고른 칸의 일이 다 끝나면 남은 칸 가운데 앞에 있는 것으로 돌아간다 */
  const tab = pick && of(pick).length ? pick : TABS.find(([t]) => of(t).length)?.[0] ?? "ask";
  const shown = of(tab);
  const all = [...qs, review, answered];
  const ago = useAgo(Math.max(...qs.map((q) => q.dataUpdatedAt)));
  const grew = useGrew(rows);
  const fetching = qs.some((q) => q.isFetching);
  const failed = all.filter((q) => q.isError && q.data === undefined);
  const loading = all.some((q) => q.isLoading);
  const scan = useScan(shown.length);
  return (
    <section className="card flush" aria-label="AI 현황">
      <div className="row" style={{ gap: 8, padding: "12px 16px 4px", alignItems: "center" }}>
        <img src="/v2/on.svg" alt="" className={`onlive${fetching || of("ask").length ? " on" : ""}`} style={{ width: 24, height: 24, flex: "none" }} />
        <h2 className="f1" style={{ fontFamily: "var(--disp)", fontSize: 16 }}>유치온</h2>
        <p className="fn num livetag" aria-live="polite"><i className={`ldot${fetching || photos.data?.working ? " spin" : ""}`} aria-hidden="true" />{photos.data?.working ? "사진을 아이별로 나누는 중" : fetching ? "확인하는 중" : ago || "지켜보는 중"}</p>
      </div>
      {loading ? <p className="m" style={{ padding: "4px 16px 14px" }}>할 일을 살펴보고 있어요.</p> : rows.length > 0 ? (
        <>
          <div className="atabs" data-on={tab} role="group" aria-label="AI 현황 나눠 보기">
            {TABS.map(([t, name]) => {
              const n = of(t).reduce((a, r) => a + r.n, 0);
              return (
                <button key={t} type="button" aria-pressed={t === tab} disabled={!n} className={t === tab ? "on" : ""} onClick={() => setPick(t)}>
                  <b className="num">{n || !failed.length ? <><span key={n}>{n}</span><small>건</small></> : <span aria-label="불러오지 못함">–</span>}</b>{name}
                </button>
              );
            })}
          </div>
          <div className="list" key={tab}>
            {shown.map((r, k) => (
              <Link key={r.key} to={r.to} className={`li arow${grew.has(r.key) ? " sweep" : ""}${k === scan ? " scan" : ""}`} style={{ minHeight: 44, gap: 10 }}>
                <b className="cap" style={{ flex: "none", width: 56, fontSize: 13, fontWeight: 700, color: "var(--ink2)", whiteSpace: "nowrap" }}>{r.place}</b>
                <p className="m f1" style={{ minWidth: 0, margin: "8px 0", lineHeight: 1.4, ...(tab === "ask" ? { color: "var(--blue-ink)", fontWeight: 600 } : {}) }}>{r.line}</p>
                <span className={`acount${tab === "ask" ? " f" : ""}`} aria-label={`${r.n}건`}><span key={r.n} className="num">{r.n}</span></span>
              </Link>
            ))}
          </div>
        </>
      ) : !failed.length && <p className="m" style={{ padding: "4px 16px 14px" }}>지금 정해 주실 일이 없어요. 새 글이 오면 여기에 알려 드려요.</p>}
      {failed.length > 0 && <button type="button" className="cap" style={{ display: "block", width: "100%", textAlign: "left", minHeight: 44, padding: "0 16px", color: "var(--blue-ink)", fontWeight: 700 }} onClick={() => failed.forEach((q) => void q.refetch())}>일부를 불러오지 못했어요. 다시 불러오기</button>}
    </section>
  );
}

/**
 * 홈 맨 위 긴급 카드(12/18 성주: 긴급만 홈 카드, 자리는 작게, 남색 카드+분홍 칩).
 * 받은함 확인 필요 중 is_urgent만 한 줄씩. 내용은 받은함 글에 있고 여기는 입구만.
 */
export function UrgentCard() {
  const q = useQueries({ queries: [{ queryKey: ["v2-urgent"], queryFn: () => allCards<{ id: string; is_urgent?: boolean; child_name: string | null; title: string }>("/api/v1/cards?filter=needs_review&risk_level=urgent&size=100").then((r) => r.items.filter((c) => c.is_urgent)) }] })[0];
  const items = q.data ?? [];
  if (q.isError && !q.data) return <section className="card"><LoadFailLine text="긴급 글을 불러오지 못했어요" onRetry={() => void q.refetch()} /></section>;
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
