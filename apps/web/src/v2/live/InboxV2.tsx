import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useReviewList } from "@/api/reviews";
import ReviewsV2 from "./ReviewsV2";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { Back, Chev } from "./Icons";
import { Face, useKidPhotos } from "./media";

/**
 * 받은함(v2). 12/22 성주: 캔버스 V2T12 그대로.
 * 머리 '받은함' → 밑줄 탭(확인 필요·진행 중·끝남) → 긴급은 맨 위 남색 카드 → 나머지는 아이별 카드(종류 · 제목 + 상태 하나)
 * → 맨 아래 묶음 줄 'AI가 넘긴 것'(누르면 ?tab=ai, 팀 검토함과 같은 데이터). 기한·보낸 분은 쓰지 않는다(12/18).
 * 데이터: GET /cards?filter=needs_review|in_progress|done (CardItem). 20건씩, 'N건 더 보기'.
 */
type CardItem = { id: string; status: string; status_label: string; child_name: string | null; request_type: string | null; title: string; is_urgent: boolean };
type CardList = { items: CardItem[]; total: number; counts?: Record<string, number> };
const KIND: Record<string, string> = { inquiry: "문의", consult: "상담", consultation: "상담", complaint: "민원" };
const TABS = [
  { k: "needs_review", label: "확인 필요", cls: "s-now" },
  { k: "in_progress", label: "진행 중", cls: "s-wait" },
  { k: "done", label: "끝남", cls: "s-wait" },
] as const;
type Tab = (typeof TABS)[number]["k"];
const PAGE = 20;
const EMPTY: Record<Tab, [string, string]> = {
  needs_review: ["확인할 글이 없어요", "새 보호자 글이 오면 여기에 표시돼요."],
  in_progress: ["진행 중인 글이 없어요", ""],
  done: ["끝난 글이 없어요", ""],
};
const Siren = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M7 18v-6a5 5 0 1 1 10 0v6" /><path d="M5 21a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v1H5z" /><path d="M21 12h1" /><path d="M18.5 4.5 18 5" /><path d="M2 12h1" /><path d="M12 2v1" /><path d="m4.93 4.93.7.7" /><path d="M12 12v6" /></svg>
);
const Spark = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="M9.94 15.5A2 2 0 0 0 8.5 14.06l-6.14-1.58a.5.5 0 0 1 0-.96L8.5 9.94A2 2 0 0 0 9.94 8.5l1.58-6.14a.5.5 0 0 1 .96 0L14.06 8.5A2 2 0 0 0 15.5 9.94l6.14 1.58a.5.5 0 0 1 0 .96L15.5 14.06a2 2 0 0 0-1.44 1.44l-1.58 6.14a.5.5 0 0 1-.96 0z" /></svg>
);

export default function InboxV2() {
  const [sp, setSp] = useSearchParams();
  const ai = sp.get("tab") === "ai";
  const reviews = useReviewList();
  const aiN = reviews.data?.filter((r) => r.allowed_actions.length).length ?? 0;
  const [tab, setTab] = useState<Tab>("needs_review");
  const [size, setSize] = useState(PAGE);
  const q = useQuery({ queryKey: ["v2-inbox", tab, size], queryFn: () => api<CardList>(`/api/v1/cards?filter=${tab}&size=${size}`), placeholderData: keepPreviousData, enabled: !ai });
  const photoOf = useKidPhotos();

  if (ai) {
    return (
      <>
        <header className="hd sm"><div className="f1"><button type="button" className="back" style={{ background: "none", border: 0, padding: 0, cursor: "pointer" }} onClick={() => setSp({}, { replace: true })}><Back />받은함</button><h1>AI가 넘긴 것</h1></div></header>
        <main className="main" style={{ paddingTop: 4 }}><ReviewsV2 /></main>
      </>
    );
  }

  const items = q.data?.items ?? [];
  const urgent = items.filter((i) => i.is_urgent);
  /* 긴급이 아닌 글은 아이별로 묶는다(서버 순서 유지, 처음 나온 아이 순서대로) */
  const groups = new Map<string, CardItem[]>();
  for (const i of items) if (!i.is_urgent) groups.set(i.child_name ?? "", [...(groups.get(i.child_name ?? "") ?? []), i]);
  const cls = TABS.find((t) => t.k === tab)!.cls;
  const total = q.data?.total ?? 0;
  const counts = q.data?.counts;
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
              <Link key={i.id} to={`/teacher/inbox/${i.id}`} className="now urg" style={{ flexDirection: "row", alignItems: "center", gap: 12, padding: "12px 14px" }}>
                <span className="ibx" style={{ background: "var(--card)", color: "var(--navy)" }}><Siren /></span>
                <div className="f1" style={{ minWidth: 0 }}>
                  <p className="w" style={{ fontSize: 16 }}>{i.child_name ? `${i.child_name} · ` : ""}{i.title}</p>
                  <p className="d" style={{ fontSize: 13 }}>긴급 {KIND[i.request_type ?? ""] ?? "문의"} · {i.status_label}</p>
                </div>
                <span style={{ color: "#fff" }}><Chev /></span>
              </Link>
            ))}
            {[...groups].map(([name, rows]) => (
              <section key={name || "-"} className="card" style={{ padding: "12px 14px 4px", gap: 2 }}>
                <div className="row"><Face name={name || "?"} photo={photoOf(name)} size={28} /><p className="hl" style={{ fontSize: 15 }}>{name || "아이 미지정"}</p></div>
                <div className="list">
                  {rows.map((i) => (
                      <Link key={i.id} to={`/teacher/inbox/${i.id}`} className="li">
                        <div className="f1" style={{ minWidth: 0 }}><p className="t" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{KIND[i.request_type ?? ""] ?? "문의"} · {i.title}</p></div>
                        <span className={cls} style={{ fontSize: 13, whiteSpace: "nowrap" }}>{i.status_label}</span>
                        <span className="chev"><Chev /></span>
                      </Link>
                  ))}
                </div>
              </section>
            ))}
            {total > items.length && (
              <button type="button" className="btn gray" style={{ height: 48 }} onClick={() => setSize((v) => v + PAGE)}>
                {Math.min(PAGE, total - items.length)}건 더 보기
              </button>
            )}
          </>
        )}
        <section className="card flush">
          <div className="list">
            <Link to="/teacher/inbox?tab=ai" className="li">
              <span className="ibx lav"><Spark /></span>
              <div className="f1"><p className="t">AI가 넘긴 것{aiN ? ` ${aiN}` : ""}</p><p className="m">AI가 선생님 확인을 요청한 일</p></div>
              <span className="chev"><Chev /></span>
            </Link>
          </div>
        </section>
      </main>
    </>
  );
}

/** 빈 화면 공통(12/18 설계 7번): 온 캐릭터, 굵은 한 줄, 다음에 생길 일 한 줄 */
export function Empty({ title, sub }: { title: string; sub?: string }) {
  return (
    <section className="card" style={{ alignItems: "center", textAlign: "center", padding: "28px 20px", gap: 8 }}>
      <img src="/v2/on.svg" alt="" style={{ width: 44, height: 44 }} />
      <p className="hl">{title}</p>
      {sub && <p className="fn">{sub}</p>}
    </section>
  );
}
