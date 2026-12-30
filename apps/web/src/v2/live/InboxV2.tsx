import { useState } from "react";
import { useSession } from "@/app/session";
import { OnState, type OnMood, LoadFail, LoadFailLine, Fail } from "./OnState";
import { SymbolMark } from "@/components/Brand";
import { useAiAnswered, TYPE_LABEL } from "@/api/requests";
import { Link, Navigate, useParams, useSearchParams } from "react-router";
import { keepPreviousData, useQueries, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { inboxReviewCount } from "@/api/cards";
import { ApiError, api } from "@/api/client";
import { Chev } from "./Icons";
import { ListRow } from "./ListRow";
import { FoldList } from "./useFold";
import { term } from "@/domain/wording";
import { useFollowups, useReviewList } from "@/api/reviews";
import { allNames, inboxReply, mixedNames, replyCard } from "./cardState";
import { ReasonSheet, dayText, submitAction } from "./ThreadActions";

/**
 * 받은함(v2). 12/22 성주: 캔버스 V2T12 그대로.
 * 머리 '받은함' → 밑줄 탭(선생님 차례·대기 중·끝남, 12/22 이름 바꿈) → 긴급은 맨 위 남색 카드 → 나머지는 아이별 카드(종류 · 제목 + 상태 하나)
 * → 맨 아래 'AI가 바로 안내했어요'(끝남 탭 묶음). 알림장 확인은 알림장에만 둔다(12/28). 기한·보낸 분은 쓰지 않는다(12/18).
 * 데이터: GET /cards?filter=needs_review|in_progress|done (CardItem). 20건씩, 'N건 더 보기'.
 */
type CardItem = { id: string; kind?: string; version: number; status: string; status_label: string; child_id?: string | null; child_name?: string | null; requester_name?: string | null; request_type: string | null; title: string; is_urgent: boolean; hold_until?: string | null; received_at?: string | null; finished_at?: string | null; assignee?: { id: string; display_name: string; role?: "teacher" | "director" } | null };
/* 12/22 성주: 줄 글은 대화 목록처럼 "누가 · 무슨 일" (보낸 분 굵게, 아래에 글 제목, 오른쪽에 지금 할 일 칩) */
/* 선생님 차례 탭의 칩은 상태 이름 대신 할 일(12/22), 나머지 탭은 서버 status_label 그대로 */
const todo = (i: CardItem, tab: string) => (tab !== "needs_review" ? term(i.status_label) : i.kind === "rule_proposal" ? "켤지 정하기" : i.kind === "director_report" ? "원장님 확인 중" : i.request_type === "consultation" && i.kind !== "reply_draft" ? "시간 확정" : i.status === "done" ? "마무리하기" : "답장 확인");
/* 보호자 글이 아닌 카드(AI가 제안한 답변 규칙)는 처리하는 화면으로 바로 간다. 답장 칸을 열면 보낼 수 없다 */
const ownWork: Record<string, { who: string; to: (id: string) => string }> = {
  rule_proposal: { who: "AI · 답변 규칙 제안", to: (id) => `/teacher/inbox/${id}` },
};
const own = (i: CardItem) => ownWork[i.kind ?? ""];
const href = (i: CardItem) => own(i)?.to(i.id) ?? `/teacher/inbox/${i.id}`;
const who = (i: CardItem) => (i.child_name ? `${i.child_name} 보호자` : "보호자"); /* 12/22: 서버 보낸 분 이름은 쓰지 않는다 */
/* 목록 줄은 누구, 종류, 제목만(12/28 성주: 받은 시각까지 있어 글이 많다). 받은 시각은 글을 열면 제목 아래에 있다 */
type CardList = { items: CardItem[]; total: number };
const cardPages = async (client: QueryClient, filter: string, pages: number, size: number): Promise<CardList> => {
  const path = `/api/v1/cards?filter=${filter}&size=${size}`;
  const load = (page: number) => client.fetchQuery({ queryKey: ["v2-inbox", filter, "page", size, page], queryFn: () => api<CardList>(`${path}&page=${page}`), staleTime: 10_000 });
  const first = await load(1);
  const items = [...first.items];
  for (let page = 2; page <= pages && items.length < first.total; page++) {
    const next = await load(page);
    if (!next.items.length) throw new Error("받은 글을 모두 불러오지 못했어요.");
    items.push(...next.items);
  }
  return { ...first, items };
};
/* 받은함을 켜 둔 동안 새 보호자 글이 저절로 보인다. 메뉴 숫자만 늘고 목록이 그대로이던 것(다른 탭을 볼 때는 쉰다) */
const LIVE = { refetchInterval: 15_000 };
const RECLASS = ["inquiry", "complaint"];
const KIND: Record<string, string> = { inquiry: "문의", consult: "상담", consultation: "상담", complaint: "민원", medication: "투약", pickup: "하원" };
const TABS = [
  { k: "needs_review", label: "선생님 차례", cls: "s-now" },
  { k: "in_progress", label: "대기 중", cls: "s-wait" },
  { k: "done", label: "끝남", cls: "s-wait" },
] as const;
type Tab = (typeof TABS)[number]["k"];
const PAGE = 20;
const EMPTY: Record<Tab, [string, string]> = {
  needs_review: ["확인할 글이 없어요", "새 보호자 글이 오면 여기에 표시돼요."],
  in_progress: ["대기 중인 글이 없어요", ""],
  done: ["끝난 글이 없어요", ""],
};
const Siren = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M7 18v-6a5 5 0 1 1 10 0v6" /><path d="M5 21a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v1H5z" /><path d="M21 12h1" /><path d="M18.5 4.5 18 5" /><path d="M2 12h1" /><path d="M12 2v1" /><path d="m4.93 4.93.7.7" /><path d="M12 12v6" /></svg>
);
export default function InboxV2() {
  const { cardId } = useParams(); /* PC 나눠 보기에서 지금 연 글 표시 */
  /* 12/23 성주 "인터랙션 스무스하게": 글에 마우스를 올리거나 누르기 시작하면 상세를 미리 받아 두어, 오른쪽이 빈 채로 기다리지 않게 한다 */
  const qc = useQueryClient();
  const warm = (id: string) => () => { void qc.prefetchQuery({ queryKey: ["v2-card", id], queryFn: () => api(`/api/v1/cards/${id}`), staleTime: 15_000 }); };
  const [sp] = useSearchParams();
  const ai = sp.get("tab") === "ai";
  const { user } = useSession();
  const [tab, setTab] = useState<Tab>("needs_review");
  const [pages, setPages] = useState(1);
  const [judgePages, setJudgePages] = useState(1);
  const [holdPages, setHoldPages] = useState(1);
  const q = useQuery({ ...LIVE, queryKey: ["v2-inbox", tab, pages], queryFn: () => cardPages(qc, tab, pages, PAGE), placeholderData: (previous, query) => query?.queryKey[1] === tab ? previous : undefined, enabled: !ai });
  /* 12/22 성주: AI가 권한 밖 문의에 정해진 안내를 바로 보낸 글도 보여야 한다(서버 out_of_scope_answered, request_rules.direct_notice_kind). 끝남 탭에 모은다 */
  const answered = useAiAnswered(!ai).data ?? [];
  const [openAns, setOpenAns] = useState(false); /* 할 일이 없는 글이라 접어 두고 숫자만 보인다 */
  /* 12/23 성주: 긴급인지 정할 글(filter=uncertain)은 선생님 차례 맨 위 "먼저 정할 글"에서 바로 고른다. 보류(filter=on_hold)는 대기 중 맨 위에 묶고, 날짜가 되면 서버가 풀어 선생님 차례로 돌려보낸다 */
  const side = useQueries({ queries: [
    { ...LIVE, queryKey: ["v2-inbox", "uncertain", judgePages], queryFn: () => cardPages(qc, "uncertain", judgePages, 50), placeholderData: keepPreviousData, enabled: !ai },
    { ...LIVE, queryKey: ["v2-inbox", "on_hold", holdPages], queryFn: () => cardPages(qc, "on_hold", holdPages, 50), placeholderData: keepPreviousData, enabled: !ai },
  ] });
  /* 원장님께 올린 글(director_report)은 원장님이 정한다 — 글 화면(ThreadV2 judge)과 같은 기준. 서버도 선생님의 재분류를 막는다(403).
     같은 글이 대기 중 탭에 "원장 확인 중"으로 이미 있으므로 선생님 차례(먼저 정할 글·숫자)에서는 뺀다 */
  const judges = tab === "needs_review" ? (side[0].data?.items ?? []).filter((i) => i.kind !== "director_report") : [];
  const allHolds = tab === "in_progress" ? side[1].data?.items ?? [] : [];
  const moreJudges = tab === "needs_review" && (side[0].data?.items.length ?? 0) < (side[0].data?.total ?? 0);
  const moreHolds = tab === "in_progress" && (side[1].data?.items.length ?? 0) < (side[1].data?.total ?? 0);
  const sideLoading = tab === "needs_review" ? side[0].isPending : tab === "in_progress" ? side[1].isPending : false;
  const sideError = tab === "needs_review" ? side[0].isLoadingError : tab === "in_progress" ? side[1].isLoadingError : false;
  /* 왜 정하지 못했는지(유치온 AI 한 줄)는 카드 상세의 draft.risk_reason. 상세는 글 화면과 같은 캐시를 쓴다 */
  const why = useQueries({ queries: judges.map((j) => ({ queryKey: ["v2-card", j.id], queryFn: () => api<{ card: { draft: { risk_reason?: string } } }>(`/api/v1/cards/${j.id}`), staleTime: 15_000 })) });
  /* 홈의 '판단할 답장'을 받은함에서도 알아보게 따로 묶는다. 뒤쪽 장에 있는 글도 빠지지 않게 답장만 모두 읽는다 */
  const reviews = useReviewList(ai ? false : undefined);
  /* 다른 부탁이 섞인 글은 종류를 함께 적는다. 답장이 끝났거나 기다리는 중이어도 이어 갈 일이 남았으면 선생님 차례에 둔다 */
  const mixed = useFollowups(!ai);
  const kinds = (i: CardItem) => allNames(KIND[i.request_type ?? ""] ?? "문의", mixed.byCard.get(i.id)).join(" · ");
  const goOn = tab === "needs_review" ? mixed.left : [];
  const elsewhere = new Set(tab === "needs_review" ? [] : mixed.left.map((c) => c.id));
  const waits = new Set((reviews.data ?? []).filter((r) => r.allowed_actions.length && inboxReply(r)).map((r) => r.target.card_id));
  const stuck = new Set((reviews.data ?? []).filter((r) => r.allowed_actions.length && replyCard(r) && !inboxReply(r)).map((r) => r.target.card_id)); /* AI가 멈춰 다시 점검해야 하는 글 */
  const replies = useQuery({ ...LIVE, queryKey: ["v2-inbox", "replies"], queryFn: () => cardPages(qc, "needs_review&kind=reply_draft", 100, 100), enabled: !ai && tab === "needs_review" && waits.size > 0 });
  const answers = tab === "needs_review" ? (replies.data?.items ?? []).filter((i) => waits.has(i.id) && !i.is_urgent) : [];
  /* 반 알림장 확인은 알림장에서만 한다(12/28 성주). 목록과 숫자에서 같이 뺀다 */
  const lists = useQueries({ queries: (["needs_review", "in_progress"] as const).map((k) => ({ ...LIVE, queryKey: ["v2-inbox", "all", k], queryFn: () => cardPages(qc, k, 100, 100), enabled: !ai })) });
  /* 탭 숫자. 따로 읽은 수끼리 빼면 한쪽만 먼저 바뀌었을 때 음수가 된다. 목록마다 뺄 글을 걸러 내고 센다 */
  const tabCount = (k: "needs_review" | "in_progress") => {
    const wait = k === "in_progress", left = new Set(mixed.left.map((c) => c.id));
    const list = lists[wait ? 1 : 0].data?.items ?? [], more = side[wait ? 1 : 0].data;
    if (!wait) {
      return inboxReviewCount({
        role: "teacher",
        reviewTotal: list.length,
        reviewItems: list,
        uncertainTotal: more?.total ?? 0,
        uncertainItems: more?.items ?? [],
        excludedReports: (more?.items ?? []).filter((c) => (c.kind === "director_report")).length,
        mixedCount: left.size,
      });
    }
    return list.filter((c) => c.kind !== "daily_note" && !left.has(c.id)).length
      + (more?.total ?? 0) - (more?.items ?? []).filter((c) => left.has(c.id)).length;
  };
  const holds = allHolds.filter((i) => !elsewhere.has(i.id));
  const [leaving, setLeaving] = useState<string[]>([]);
  const [urgentFor, setUrgentFor] = useState<CardItem | null>(null);
  const [judgeErr, setJudgeErr] = useState("");
  const settle = (id: string) => {
    setLeaving((v) => [...v, id]);
    setTimeout(() => { void qc.invalidateQueries({ queryKey: ["v2-inbox"] }); void qc.invalidateQueries({ queryKey: ["v2-urgent"] }); void qc.invalidateQueries({ queryKey: ["cards"] }); setLeaving((v) => v.filter((x) => x !== id)); }, 260);
  };
  const normal = async (j: CardItem) => {
    setJudgeErr("");
    try {
      await api(`/api/v1/cards/${j.id}/reclassify`, { method: "POST", body: JSON.stringify({ version: j.version, risk_level: "normal", reason: "담임 판단" }) });
      settle(j.id);
    } catch (e) {
      /* 409면 최신 글을 새로 불러온다(목록은 30초 동안 옛 판 번호를 쓰므로 다시 눌러도 계속 막힌다) */
      if (e instanceof ApiError && e.status === 409) {
        void qc.invalidateQueries({ queryKey: ["v2-inbox"] }); void qc.invalidateQueries({ queryKey: ["v2-card", j.id] });
        setJudgeErr(e.code === "CARD_VERSION_CONFLICT" ? "그 사이 글이 바뀌어서 새로 불러왔어요. 내용을 보고 다시 눌러 주세요." : `${e.message} 최신 내용을 새로 불러왔어요.`);
      } else setJudgeErr(e instanceof Error && e.message ? e.message : "정하지 못했어요. 다시 눌러 주세요.");
    }
  };

  if (ai) return <Navigate to="/teacher/home" replace />; /* AI 확인 요청은 홈 AI 현황에서 그 일을 하는 화면으로 간다 */

  const skip = new Set([...judges, ...holds, ...answers].map((j) => j.id));
  const items = (q.data?.items ?? []).filter((i) => !skip.has(i.id) && !elsewhere.has(i.id) && i.kind !== "daily_note");
  /* 12/24 QA: 끝난 긴급 글이 끝남 탭에서도 지금 급한 일처럼 맨 위에 떴다. 끝남에서는 다른 글과 같은 줄로 보인다 */
  const urgent = tab === "done" ? [] : items.filter((i) => i.is_urgent);
  /* 원장님이 담당을 바꾼 글은 서버가 대기 중으로 옮긴다. 왜 옮겨졌는지 지금 담당을 보인다 */
  const moved = (i: CardItem) => (tab === "in_progress" && i.kind !== "director_report" && i.assignee && user && i.assignee.id !== user.id ? i.assignee.role === "director" ? "원장님 담당" : `${i.assignee.display_name.replace(/ ?선생님$/, "")} 선생님 담당` : "");
  /* 12/22: 아이별 묶음 대신 탭 하나를 한 묶음으로(선생님 차례 · 기다리는 중 · 끝남), 서버 순서 유지 */
  const rest = tab === "done" ? items : items.filter((i) => !i.is_urgent);
    const total = q.data?.total ?? 0;
  /* 12/22 성주: 어느 탭에서나 같은 접는 카드 하나(제목 줄 + 숫자, 누르면 그 자리에서 펼침).
     12/29 성주: 끝남 탭에서는 맨 위. 맨 아래 '더 보기' 밑에 있으면 있는 줄 모른다 */
  const aiCard = answered.length > 0 && (
    <section className="card rlist" aria-label="AI가 바로 안내한 글">
      <button type="button" className="rrow" aria-expanded={openAns} onClick={() => setOpenAns((v) => !v)}>
        <SymbolMark className="size-8 flex-none" />
        <span className="rmain"><b>AI가 바로 안내했어요 {answered.length}</b></span>
        <span className="chev" style={{ transform: openAns ? "rotate(90deg)" : "none", transition: "transform var(--t2) var(--ease)" }}><Chev /></span>
      </button>
      {openAns && answered.map((r) => (
        <ListRow key={r.id} to={`/teacher/inbox/ai/${r.id}`} name={r.child_name} childId={r.child_id} title={r.title ?? "제목 없음"} state="안내함"
          meta={`${r.child_name ? `${r.child_name} 보호자` : "보호자"} · ${TYPE_LABEL[r.type] ?? "문의"}`} />
      ))}
    </section>
  );
  return (
    <>
      <header className="hd"><div className="f1"><h1>받은함</h1><p className="sub">보호자 글</p></div></header>
      <div className="under" role="tablist" aria-label="받은함 상태">
        {TABS.map((t) => (
          <button key={t.k} type="button" role="tab" aria-selected={tab === t.k} className={tab === t.k ? "on" : ""} onClick={() => { if (tab !== t.k) { setTab(t.k); setPages(1); } }}>
            {t.label}{(() => {
              const n = t.k === "done" ? 0 : tabCount(t.k);
              return n ? <b className="num">{n}</b> : null;
            })()}
          </button>
        ))}
      </div>
      <main className="main" style={{ paddingTop: 12 }}>
        {tab === "done" && aiCard}
        {tab === "needs_review" && side[0].isLoadingError && <LoadFailLine text="먼저 정할 글을 불러오지 못했어요" onRetry={() => void side[0].refetch()} />}
        {tab === "in_progress" && side[1].isLoadingError && <LoadFailLine text="보류한 글을 불러오지 못했어요" onRetry={() => void side[1].refetch()} />}
        {q.isPending ? (
          <OnState mood="working" title="받은 글을 불러오는 중이에요" status />
        ) : q.isLoadingError ? (
          <LoadFail title="받은함을 불러오지 못했어요" onRetry={() => void q.refetch()} />
        ) : sideLoading && !items.length ? (
          <OnState mood="working" title="받은 글을 불러오는 중이에요" status />
        ) : !q.isLoading && !sideError && !items.length && !judges.length && !holds.length && !answers.length && !goOn.length && !moreJudges && !moreHolds && total <= (q.data?.items.length ?? 0) ? (
          <Empty title={EMPTY[tab][0]} sub={EMPTY[tab][1]} />
        ) : (
          <>
            {urgent.map((i) => (
              <Link key={i.id} to={`/teacher/inbox/${i.id}`} aria-current={cardId === i.id ? "page" : undefined} onPointerEnter={warm(i.id)} onFocus={warm(i.id)} className="now urg" style={{ flexDirection: "row", alignItems: "center", gap: 12, padding: "12px 14px" }}>
                <span className="ibx" style={{ background: "#fff", color: "var(--navy)" }}><Siren /></span>
                <div className="f1" style={{ minWidth: 0 }}>
                  <p className="d" style={{ fontSize: 13 }}>긴급 · {who(i)} · {kinds(i)}</p>
                  <p className="w" style={{ fontSize: 16, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{i.title}</p>
                </div>
                <span style={{ color: "#fff" }}><Chev /></span>
              </Link>
            ))}
            {goOn.length > 0 && (
              <section className="card rlist" aria-label="이어 갈 부탁이 남은 글">
                {goOn.map((i) => (
                  <ListRow key={i.id} to={`/teacher/inbox/${i.id}`} current={cardId === i.id} onWarm={warm(i.id)} name={i.child_name} childId={i.child_id} title={i.title} state={`${mixedNames(mixed.byCard.get(i.id))[0]} 이어 가기`} mine meta={`${who(i)} · ${kinds(i)}`} />
                ))}
              </section>
            )}
            {judges.length > 0 && (
              <>
                <p className="ihead r">먼저 정할 글 {judges.length}</p>
                {judgeErr && <Fail>{judgeErr}</Fail>}
                {judges.map((j, k) => (
                  <article key={j.id} className={`judge${leaving.includes(j.id) ? " leaving" : ""}`} aria-label={`${who(j)} 글, 긴급인지 정해 주세요`}>
                    <Link to={`/teacher/inbox/${j.id}`} onPointerEnter={warm(j.id)} onFocus={warm(j.id)} style={{ display: "flex", flexDirection: "column", gap: 4, color: "inherit", textDecoration: "none" }}>
                      <span className="t">{who(j)} · {kinds(j)}</span>
                      <b>{j.title}</b>
                      <span className="jwhy">유치온 AI: {why[k]?.data?.card.draft.risk_reason?.trim() || "글만으로는 긴급인지 알기 어려워요."}</span>
                    </Link>
                    {/* 서버는 문의·민원만 다시 분류한다(RECLASSIFY_TYPES). 상담은 글을 열어 확인을 먼저 남긴다 */}
                    {RECLASS.includes(j.request_type ?? "") && <div className="acts">
                      <button type="button" className="n" onClick={() => normal(j)}>일반으로</button>
                      <button type="button" className="u" onClick={() => setUrgentFor(j)}>긴급으로</button>
                    </div>}
                  </article>
                ))}
              </>
            )}
            {moreJudges && <button type="button" className="btn gray" style={{ height: 48 }} disabled={side[0].isPlaceholderData} onClick={() => setJudgePages((n) => n + 1)}>{side[0].isPlaceholderData ? "더 불러오는 중" : "먼저 정할 글 더 보기"}</button>}
            {answers.length > 0 && (
              <>
                <p className="ihead">판단할 답장 {answers.length}</p>
                <section className="card rlist">
                  {answers.map((i) => (
                    <ListRow key={i.id} to={`/teacher/inbox/${i.id}`} current={cardId === i.id} onWarm={warm(i.id)} name={i.child_name} childId={i.child_id} title={i.title} state="판단 필요" mine
                      meta={`${who(i)} · ${kinds(i)}`} />
                  ))}
                </section>
              </>
            )}
            {(judges.length > 0 || answers.length > 0) && rest.length > 0 && <p className="ihead">나머지 할 일 {rest.length}</p>}
            {holds.length > 0 && (
              <>
                <p className="ihead">보류한 글 {holds.length}</p>
                <section className="card rlist">
                  {holds.map((i) => (
                    <ListRow key={i.id} to={`/teacher/inbox/${i.id}`} current={cardId === i.id} onWarm={warm(i.id)} name={i.child_name} childId={i.child_id} title={i.title} state="보류"
                      meta={`${who(i)} · ${kinds(i)}${i.hold_until ? ` · ${dayText(i.hold_until)}까지` : ""}`} />
                  ))}
                </section>
                {rest.length > 0 && <p className="ihead">기다리는 글 {rest.length}</p>}
              </>
            )}
            {moreHolds && <button type="button" className="btn gray" style={{ height: 48 }} disabled={side[1].isPlaceholderData} onClick={() => setHoldPages((n) => n + 1)}>{side[1].isPlaceholderData ? "더 불러오는 중" : "보류한 글 더 보기"}</button>}
            {rest.length > 0 && (
              <section className="card rlist">
                <FoldList items={rest} scope={tab}>{(i) => (
                  <ListRow key={i.id} to={href(i)} current={cardId === i.id} onWarm={warm(i.id)} name={i.child_name} childId={i.child_id} title={i.title} state={moved(i) || (tab === "needs_review" && stuck.has(i.id) ? "다시 점검" : todo(i, tab))} mine={tab === "needs_review" && i.kind !== "director_report"}
                    meta={[own(i)?.who ?? `${who(i)} · ${kinds(i)}`, tab === "done" && i.is_urgent ? "긴급이었던 글" : ""].filter(Boolean).join(" · ")} />
                )}</FoldList>
              </section>
            )}
            {total > (q.data?.items.length ?? 0) && (
              <button type="button" className="btn gray" style={{ height: 48 }} disabled={q.isPlaceholderData} onClick={() => setPages((v) => v + 1)}>
                {q.isPlaceholderData ? "더 불러오는 중" : "더 보기"}
              </button>
            )}
          </>
        )}
        {tab !== "done" && aiCard}
      </main>
      {urgentFor && (
        <ReasonSheet kind="urgent" onClose={() => setUrgentFor(null)} onSubmit={async (b) => {
          await submitAction(urgentFor.id, urgentFor.version, b);
          const id = urgentFor.id; setUrgentFor(null); settle(id);
        }} />
      )}
    </>
  );
}

/** 빈 화면 공통(12/18 설계 7번): 온 캐릭터, 굵은 한 줄, 다음에 생길 일 한 줄 */
export function Empty({ title, sub, mood }: { title: string; sub?: string; mood?: OnMood }) {
  return <OnState mood={mood ?? "empty"} title={title} sub={sub} />;
}
