import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useQueries } from "@tanstack/react-query";
import { api } from "@/api/client";
import { careToCheck, useCareRequests } from "@/api/care";
import { monthRange, thisWeek, useClassId, useKids } from "./media";
import ReviewSheet, { reviewLine } from "./ReviewsV2";
import { useFollowups, useReviewList, type StaffReview } from "@/api/reviews";
import { useAiAnswered } from "@/api/requests";
import { fetchNotes } from "@/api/notes";
import { LoadFailLine } from "./OnState";
import { inboxReply, lineOf, replyCard } from "./cardState";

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
type Card = { id: string; kind?: string; request_type: string | null; child_name?: string | null; is_urgent?: boolean };
/* 홈의 줄은 이 다섯 화면뿐이다(12/28 성주). 서버의 확인 종류가 늘어도 줄을 늘리지 않고, 갈 곳이 없으면 받은함에 센다 */
const PLACES = ["받은함", "알림장", "상담", "사진", "일정"];
type Row = { tab: Tab; place: string; line: string; n: number; to: string; name?: string | null; many?: string; ids?: string[]; screen?: string };
const TABS: [Tab, string][] = [["ask", "정해 주세요"], ["send", "보내기만"], ["done", "AI가 끝냄"]];

/* 처리하는 화면에 단추가 없는 드문 확인이 들어갈 줄. 홈의 그 줄에서 아래 창으로 끝낸다(12/28) */
const placeOf = (r: StaffReview) => {
  const w = r.target.work_type;
  if (r.target.source_kind === "staff_instruction") return "받은함";
  if (w === "photo") return "사진";
  if (r.kind === "daily_note" || w === "daily_note") return "알림장";
  if (w === "consult_prep" || w === "consult_summary" || r.kind === "consult_summary") return "상담";
  if (w === "event_check" || w === "correction") return "일정";
  return "받은함"; /* 받은함에서 글을 찾지 못한 섞인 부탁, 오늘 케어에 안 보이는 다른 날의 투약·하원 */
};
const TYPE: Record<string, string> = { inquiry: "문의", consultation: "상담", complaint: "민원" };
/* 받침이 있든 없든 읽히게 이름 뒤에 바로 무슨 일을 붙인다 */
const named = (name: string | null | undefined, what: string) => (name ? `${name} ${what}` : what);

/* 몇 초 전에 다시 읽었는지. 30초마다 다시 읽고, 화면으로 돌아오면 바로 읽는다(react-query 기본) */
function useAgo(at: number) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 5000); return () => clearInterval(t); }, []);
  if (!at) return "";
  const s = Math.max(0, Math.round((now - at) / 1000));
  return s < 10 ? "방금 확인" : s < 60 ? `${s}초 전 확인` : `${Math.round(s / 60)}분 전 확인`;
}
export function AgentSummary() {
  const cls = useClassId();
  const { today } = thisWeek();
  const month = monthRange(today);
  const qs = useQueries({
    queries: [
      { enabled: !!cls, refetchInterval: 30_000, queryKey: ["v2-sum-notes", cls, today], queryFn: () => fetchNotes(cls, today).then((items) => { const of = (f: (n: typeof items[number]) => boolean) => items.filter(f).length; return { kid: items.find((n) => n.status !== "ready" && n.status !== "sent")?.child_id, check: of((n) => n.status !== "ready" && n.status !== "sent"), left: of((n) => n.status !== "sent"), sent: of((n) => n.status === "sent") }; }) },
      { refetchInterval: 30_000, queryKey: ["v2-sum-cards"], queryFn: () => allCards<Card>("/api/v1/cards?filter=needs_review&size=100").then((r) => r.items) },
      { enabled: !!cls, refetchInterval: 30_000, queryKey: ["v2-sum-photos", cls, today], queryFn: () => api<{ items: { status: string }[]; blurry?: string[]; review: { decision: string; photo_id: string }[] }>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${today}`).then((r) => ({ faces: r.review.filter((x) => x.decision === "ambiguous" && !r.blurry?.includes(x.photo_id) /* 흐려서 뺀 사진은 묻지 않는다 */).length, working: r.items.some((p) => p.status === "processing"), sorted: r.items.filter((p) => p.status === "ready" || p.status === "published").length })) },
      { refetchInterval: 30_000, queryKey: ["v2-sum-cal", month.from], queryFn: () => api<{ items: { conflict?: boolean; title: string; date: string }[] }>(`/api/v1/calendar?from=${month.from}&to=${month.to}`).then((r) => r.items.filter((e, i, all) => e.conflict && all.findIndex((x) => x.conflict && x.title === e.title) === i)) },
      /* 12/23: 긴급인지 정할 글(서버 filter=uncertain)은 슈퍼바이저가 선생님께 묻는 일 */
      { refetchInterval: 30_000, queryKey: ["v2-inbox", "uncertain"], queryFn: () => allCards<Card>("/api/v1/cards?filter=uncertain&size=100") },
    ],
  });
  const [notes, cards, photos, cal, judge] = qs;
  const review = useReviewList();
  const answered = useAiAnswered(true);
  const reviews = review.data?.filter((r) => r.allowed_actions.length && r.target.source_kind !== "daily_note_revision") ?? [];
  const mixed = useFollowups();
  const care = useCareRequests(cls, false, true);
  const kids = useKids();
  /* 받은함: 긴급인지 정할 글 + AI가 확인을 부탁한 글. 같은 글은 한 번만 세고, 긴급 글은 위의 긴급 카드가 맡는다.
     긴급인지 정하는 일은 문의·민원만(서버 RECLASSIFY_TYPES)이고, 원장님께 올린 글은 원장님이 정한다 */
  const open = [...(cards.data ?? []), ...(judge.data?.items ?? [])];
  const byCard = new Map(reviews.filter((r) => r.target.card_id).map((r) => [r.target.card_id!, r]));
  const judges = (judge.data?.items ?? []).filter((c) => c.kind !== "director_report" && ["inquiry", "complaint"].includes(c.request_type ?? ""));
  /* 다른 부탁이 섞인 글도 받은함의 그 글에서 끝낸다. 답장 확인도 있는 글은 한 번만 세고, 맨 위 긴급 카드에 있는 글은 거기서 센다 */
  const mixes = reviews.flatMap((r) => mixed.cardOf(r) ?? []).filter((c) => !(c.is_urgent && c.filter === "needs_review"));
  const asks = [...new Map([...mixes, ...judges, ...open.filter((c) => byCard.has(c.id) && c.kind !== "daily_note" && c.kind !== "director_report" && !c.is_urgent)].map((c) => [c.id, c])).values()];
  const askLine = (c: Card) => {
    const r = byCard.get(c.id), what = TYPE[c.request_type ?? ""] ?? "글", mix = mixed.byCard.get(c.id);
    if (mix && !r && !judges.some((j) => j.id === c.id)) return reviewLine(mix[0], c.request_type);
    return named(c.child_name, judges.some((j) => j.id === c.id) ? `${what}, 긴급인지 정하기` : c.kind === "consult_slots" ? "상담 시간, 확인하고 정하기" : r && replyCard(r) && !inboxReply(r) ? `${what}, AI가 답장을 못 썼어요` : `${what}, 답장 판단하기`);
  };
  const checking = new Set(review.data?.map((r) => r.target.card_id)); /* AI가 다시 점검하고 있는 글도 아직 보낼 수 없다 */
  const drafts = (cards.data ?? []).filter((c) => c.kind === "reply_draft" && !c.is_urgent && !checking.has(c.id) && !mixed.byCard.has(c.id));
  const cardTo = (list: Card[]) => (list.length === 1 ? `/teacher/inbox/${list[0].id}` : "/teacher/inbox");
  /* 오늘 케어에 보이는 요청은 바로 아래 '오늘 케어' 카드가 센다. 다른 날 요청처럼 거기 없는 것만 여기에 남긴다 */
  const extra = care.isLoading || mixed.loading ? [] : reviews.filter((r) => !r.target.card_id && !mixed.cardOf(r) && !care.data?.some((c) => careToCheck(c, today) && c.id === r.target.source_id && c.type === r.target.work_type));
  const note = notes.data, faces = photos.data?.faces ?? 0, clash = cal.data ?? [];
  const kid = kids.data?.find((k) => k.id === note?.kid)?.display_name;
  const direct: Row[] = [
    { tab: "ask", place: "받은함", n: asks.length, to: cardTo(asks), line: asks[0] ? askLine(asks[0]) : "", name: asks[0]?.child_name, many: "확인할 글" },
    { tab: "ask", place: "알림장", n: note?.check ?? 0, to: "/teacher/notes/check", line: named(kid, "알림장 확인"), name: kid, many: "확인할 알림장" },
    { tab: "ask", place: "사진", n: faces, to: "/teacher/photos/faces", line: `이름 확인할 얼굴 ${faces}개` },
    { tab: "ask", place: "일정", n: clash.length, to: clash.length === 1 ? `/teacher/calendar?date=${clash[0].date}` : "/teacher/calendar", line: `${clash[0]?.title} 날짜 확인`, name: clash[0]?.title, many: "확인할 일정" },
    /* 선생님이 모든 초안을 확인한 뒤에만 반 전체를 보낼 수 있다 */
    { tab: "send", place: "알림장", n: note && !note.check ? note.left : 0, to: "/teacher/notes/check", line: "모두 확인했어요. 보내기만 남았어요" },
    { tab: "send", place: "받은함", n: drafts.length, to: cardTo(drafts), line: drafts.length ? lineOf(named(drafts[0].child_name, `${TYPE[drafts[0].request_type ?? ""] ?? "글"} 답장 보내기`), drafts[0].child_name, drafts.length, "보낼 답장") : "" },
    { tab: "done", place: "사진", n: photos.data?.sorted ?? 0, to: "/teacher/photos", line: "오늘 사진을 정리했어요" },
    { tab: "done", place: "받은함", n: answered.data?.length ?? 0, to: "/teacher/inbox", line: "권한 밖 문의에 바로 안내했어요" },
  ];
  /* 화면마다 한 줄. 화면에서 할 일과 드문 확인이 함께 있으면 한 줄에 세고, 누르면 아래 창에서 고른다 */
  const rows: Row[] = [
    ...PLACES.map((place): Row => {
      const own = direct.find((r) => r.tab === "ask" && r.place === place && r.n > 0);
      const list = extra.filter((r) => placeOf(r) === place);
      const n = (own?.n ?? 0) + list.length;
      /* 사진은 얼굴 수를 이미 글에 적었다 */
      const text = (count: number) => own && !own.many ? (list.length && count > own.n ? `${own.line} 외 ${list.length}건` : own.line)
        : own ? lineOf(own.line, own.name, count, own.many!) : list[0] ? lineOf(reviewLine(list[0]), list[0].child_name, count, `확인할 ${place === "받은함" ? "글" : place}`) : "";
      return { tab: "ask", place, n, line: text(n), to: own?.to ?? "", screen: own && text(own.n), ids: list.length ? list.map((r) => r.id) : undefined };
    }),
    ...direct.filter((r) => r.tab !== "ask"),
  ].filter((r) => r.n > 0);
  const [params, setParams] = useSearchParams();
  const asked = params.get("review"); /* 옛 주소로 온 확인은 창을 바로 연다 */
  const [sheet, setSheet] = useState<Pick<Row, "ids" | "place" | "screen" | "to"> | null>(asked ? { ids: [asked], place: "", to: "" } : null);
  useEffect(() => { if (asked) setParams({}, { replace: true }); }, [asked, setParams]);
  const [pick, setPick] = useState<Tab | null>(null);
  const of = (t: Tab) => rows.filter((r) => r.tab === t);
  /* 고른 칸의 일이 다 끝나면 남은 칸 가운데 앞에 있는 것으로 돌아간다 */
  const tab = pick && of(pick).length ? pick : TABS.find(([t]) => of(t).length)?.[0] ?? "ask";
  /* 세 줄만 보이고 나머지는 눌러 펼친다(12/28 성주: 줄이 많다) */
  const list = of(tab).sort((a, b) => PLACES.indexOf(a.place) - PLACES.indexOf(b.place));
  const [more, setMore] = useState(false);
  const shown = more ? list : list.slice(0, 3);
  const hidden = list.slice(3).reduce((sum, r) => sum + r.n, 0);
  const all = [...qs, review, answered, care];
  const ago = useAgo(Math.max(...qs.map((q) => q.dataUpdatedAt)));
  const fetching = qs.some((q) => q.isFetching);
  const failed = all.filter((q) => q.isError && q.data === undefined);
  const loading = all.some((q) => q.isLoading);
  return (<>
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
                <button key={t} type="button" aria-pressed={t === tab} disabled={!n} className={t === tab ? "on" : ""} onClick={() => { setPick(t); setMore(false); }}>
                  <b className="num">{n || !failed.length ? <><span key={n}>{n}</span><small>건</small></> : <span aria-label="불러오지 못함">–</span>}</b>{name}
                </button>
              );
            })}
          </div>
          <div className="list" key={tab}>
            {shown.map((r) => {
              const inner = <>
                <b className="cap" style={{ flex: "none", width: 56, fontSize: 13, fontWeight: 700, color: "var(--ink2)", whiteSpace: "nowrap" }}>{r.place}</b>
                <p className="m f1" style={{ minWidth: 0, margin: "8px 0", lineHeight: 1.4, ...(tab === "ask" ? { color: "var(--blue-ink)", fontWeight: 600 } : {}) }}>{r.line}</p>
                <span className={`acount${tab === "ask" ? " f" : ""}`} aria-label={`${r.n}건`}><span key={r.n} className="num">{r.n}</span></span>
              </>;
              return !r.ids
                ? <Link key={r.place} to={r.to} className="li arow" style={{ minHeight: 44, gap: 10 }}>{inner}</Link>
                : <button key={r.place} type="button" className="li arow" style={{ minHeight: 44, gap: 10, width: "100%", textAlign: "left" }} onClick={() => setSheet(r)}>{inner}</button>;
            })}
          </div>
          {hidden > 0 && <button type="button" className="cap" aria-expanded={more} style={{ display: "block", width: "100%", minHeight: 44, padding: "0 16px", color: "var(--blue-ink)", fontWeight: 700, textAlign: "center" }} onClick={() => setMore(!more)}>{more ? "접기" : `나머지 ${hidden}건 보기`}</button>}
        </>
      ) : !failed.length && <p className="m" style={{ padding: "4px 16px 14px" }}>지금 정해 주실 일이 없어요. 새 글이 오면 여기에 알려 드려요.</p>}
      {failed.length > 0 && <button type="button" className="cap" style={{ display: "block", width: "100%", textAlign: "left", minHeight: 44, padding: "0 16px", color: "var(--blue-ink)", fontWeight: 700 }} onClick={() => failed.forEach((q) => void q.refetch())}>일부를 불러오지 못했어요. 다시 불러오기</button>}
    </section>
    {sheet?.ids && <ReviewSheet ids={sheet.ids} also={sheet.screen ? { place: sheet.place, line: sheet.screen, to: sheet.to } : undefined} onClose={() => setSheet(null)} />}
  </>);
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
