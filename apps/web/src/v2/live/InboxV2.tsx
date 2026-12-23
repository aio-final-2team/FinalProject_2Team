import { useState } from "react";
import { OnState, type OnMood } from "./OnState";
import { SymbolMark } from "@/components/Brand";
import { useAiAnswered, TYPE_LABEL } from "@/api/requests";
import { Link, Navigate, useParams, useSearchParams } from "react-router";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { Chev } from "./Icons";
import { Face, useKidPhotos } from "./media";

/**
 * 받은함(v2). 12/22 성주: 캔버스 V2T12 그대로.
 * 머리 '받은함' → 밑줄 탭(선생님 차례·대기 중·끝남, 12/22 이름 바꿈) → 긴급은 맨 위 남색 카드 → 나머지는 아이별 카드(종류 · 제목 + 상태 하나)
 * → 맨 아래 'AI가 바로 안내했어요'(끝남 탭 묶음). AI 확인 요청은 12/22 홈으로(/teacher/checks). 기한·보낸 분은 쓰지 않는다(12/18).
 * 데이터: GET /cards?filter=needs_review|in_progress|done (CardItem). 20건씩, 'N건 더 보기'.
 */
type CardItem = { id: string; kind?: string; status: string; status_label: string; child_name: string | null; requester_name?: string | null; request_type: string | null; title: string; is_urgent: boolean };
/* 12/22 성주: 줄 글은 대화 목록처럼 "누가 · 무슨 일" (보낸 분 굵게, 아래에 글 제목, 오른쪽에 지금 할 일 칩) */
/* 선생님 차례 탭의 칩은 상태 이름 대신 할 일(12/22), 나머지 탭은 서버 status_label 그대로 */
const todo = (i: CardItem, tab: string) => (tab !== "needs_review" ? i.status_label : i.kind === "daily_note" ? "알림장 확인" : i.kind === "rule_proposal" ? "켤지 정하기" : i.kind === "director_report" ? "원장님 확인 중" : i.request_type === "consultation" ? "시간 확정" : "답장 확인");
/* 보호자 글이 아닌 카드(반 알림장 확인·AI가 제안한 답변 규칙)는 처리하는 화면으로 바로 간다. 답장 칸을 열면 보낼 수 없다 */
const ownWork: Record<string, { who: string; to: (id: string) => string }> = {
  daily_note: { who: "우리 반 · 알림장", to: () => "/teacher/notes/check" },
  rule_proposal: { who: "AI · 답변 규칙 제안", to: (id) => `/teacher/old/inbox/${id}` },
};
const own = (i: CardItem) => ownWork[i.kind ?? ""];
const href = (i: CardItem) => own(i)?.to(i.id) ?? `/teacher/inbox/${i.id}`;
const who = (i: CardItem) => (i.child_name ? `${i.child_name} 보호자` : "보호자"); /* 12/22: 서버 보낸 분 이름은 쓰지 않는다 */
type CardList = { items: CardItem[]; total: number; counts?: Record<string, number> };
const KIND: Record<string, string> = { inquiry: "문의", consult: "상담", consultation: "상담", complaint: "민원", medication: "투약", pickup: "귀가" };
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
  const [tab, setTab] = useState<Tab>("needs_review");
  const [size, setSize] = useState(PAGE);
  const q = useQuery({ queryKey: ["v2-inbox", tab, size], queryFn: () => api<CardList>(`/api/v1/cards?filter=${tab}&size=${size}`), placeholderData: keepPreviousData, enabled: !ai });
  const photoOf = useKidPhotos();
  /* 12/22 성주: AI가 권한 밖 문의에 정해진 안내를 바로 보낸 글도 보여야 한다(서버 out_of_scope_answered, request_rules.direct_notice_kind). 끝남 탭에 모은다 */
  const answered = useAiAnswered(!ai).data ?? [];
  const [openAns, setOpenAns] = useState(false); /* 할 일이 없는 글이라 접어 두고 숫자만 보인다 */

  if (ai) return <Navigate to="/teacher/checks" replace />; /* 12/22: AI 확인 요청은 홈 → 확인을 기다리는 일로 옮겼다 */

  const items = q.data?.items ?? [];
  const urgent = items.filter((i) => i.is_urgent);
  /* 12/22: 아이별 묶음 대신 탭 하나를 한 묶음으로(선생님 차례 · 기다리는 중 · 끝남), 서버 순서 유지 */
  const rest = items.filter((i) => !i.is_urgent);
    const total = q.data?.total ?? 0;
  const counts = q.data?.counts;
  const aside = (counts?.uncertain ?? 0) + (counts?.on_hold ?? 0) + (counts?.unassigned ?? 0); /* 세 탭 어디에도 안 나오는 글 */
  return (
    <>
      <header className="hd"><div className="f1"><h1>받은함</h1><p className="sub">보호자 글</p></div></header>
      <div className="under" role="tablist" aria-label="받은함 상태">
        {TABS.map((t) => (
          <button key={t.k} type="button" role="tab" aria-selected={tab === t.k} className={tab === t.k ? "on" : ""} onClick={() => { setTab(t.k); setSize(PAGE); }}>
            {t.label}{t.k !== "done" && counts?.[t.k] ? <b className="num">{counts[t.k]}</b> : null}
          </button>
        ))}
      </div>
      <main className="main" style={{ paddingTop: 12 }}>
        {q.isError ? (
          <Empty title="받은함을 불러오지 못했어요" sub="잠시 뒤 다시 열어 주세요." />
        ) : !q.isLoading && !items.length ? (
          <Empty title={EMPTY[tab][0]} sub={EMPTY[tab][1]} />
        ) : (
          <>
            {urgent.map((i) => (
              <Link key={i.id} to={`/teacher/inbox/${i.id}`} aria-current={cardId === i.id ? "page" : undefined} onPointerEnter={warm(i.id)} onFocus={warm(i.id)} className="now urg" style={{ flexDirection: "row", alignItems: "center", gap: 12, padding: "12px 14px" }}>
                <span className="ibx" style={{ background: "#fff", color: "#0B1F3A" }}><Siren /></span>
                <div className="f1" style={{ minWidth: 0 }}>
                  <p className="w" style={{ fontSize: 16 }}>{who(i)}</p>
                  <p className="d" style={{ fontSize: 14, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>긴급 {KIND[i.request_type ?? ""] ?? "문의"} · {i.title}</p>
                </div>
                <span style={{ color: "#fff" }}><Chev /></span>
              </Link>
            ))}
            {rest.length > 0 && (
              <section className="card rlist">
                {rest.map((i) => (
                  <Link key={i.id} to={href(i)} aria-current={cardId === i.id ? "page" : undefined} onPointerEnter={warm(i.id)} onFocus={warm(i.id)} className="rrow">
                    <Face name={i.child_name || "?"} photo={photoOf(i.child_name ?? "")} size={32} />
                    <span className="rmain">
                      <span className="rst"><span className={tab === "needs_review" ? "act" : ""}>{todo(i, tab)}</span> · {own(i)?.who ?? `${who(i)} · ${KIND[i.request_type ?? ""] ?? "문의"}`}</span>
                      <b>{i.title}</b>
                    </span>
                    <span className="chev"><Chev /></span>
                  </Link>
                ))}
              </section>
            )}
            {total > items.length && (
              <button type="button" className="btn gray" style={{ height: 48 }} onClick={() => setSize((v) => v + PAGE)}>
                {Math.min(PAGE, total - items.length)}건 더 보기
              </button>
            )}
          </>
        )}
        {/* 12/22 성주: 탭마다 모양이 바뀌지 않게 어느 탭에서나 같은 접는 카드 하나(제목 줄 + 숫자, 누르면 그 자리에서 펼침) */}
        {answered.length > 0 && (
          <section className="card rlist" aria-label="AI가 바로 안내한 글">
            <button type="button" className="rrow" aria-expanded={openAns} onClick={() => setOpenAns((v) => !v)}>
              <SymbolMark className="size-8 flex-none" />
              <span className="rmain"><span className="rst">권한 밖 문의라 정해진 안내를 보냈어요</span><b>AI가 바로 안내했어요 {answered.length}</b></span>
              <span className="chev" style={{ transform: openAns ? "rotate(90deg)" : "none", transition: "transform .2s" }}><Chev /></span>
            </button>
            {openAns && answered.map((r) => (
              <Link key={r.id} to={`/teacher/inbox/ai/${r.id}`} className="rrow">
                <Face name={r.child_name || "?"} photo={photoOf(r.child_name ?? "")} size={32} />
                <span className="rmain">
                  <span className="rst"><span className="ai">AI 안내함</span> · {r.child_name ? `${r.child_name} 보호자` : "보호자"} · {TYPE_LABEL[r.type] ?? "문의"}</span>
                  <b>{r.title ?? "제목 없음"}</b>
                </span>
                <span className="chev"><Chev /></span>
              </Link>
            ))}
          </section>
        )}
        <Link to="/teacher/old/inbox?filter=judge" className="txtbtn" style={{ alignSelf: "center", minHeight: 44, display: "inline-flex", alignItems: "center", gap: 2, color: "var(--ink2)", fontSize: 14, fontWeight: 600 }}>판단 필요·보류한 글 보기{aside > 0 && <b className="num">{aside}</b>}<Chev /></Link>
      </main>
    </>
  );
}

/** 빈 화면 공통(12/18 설계 7번): 온 캐릭터, 굵은 한 줄, 다음에 생길 일 한 줄 */
export function Empty({ title, sub, mood }: { title: string; sub?: string; mood?: OnMood }) {
  return <OnState mood={mood ?? (title.endsWith("못했어요") ? "error" : "empty")} title={title} sub={sub} />;
}
