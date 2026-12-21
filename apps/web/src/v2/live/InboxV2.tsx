import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useReviewList } from "@/api/reviews";
import ReviewsV2 from "./ReviewsV2";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { Chev } from "./Icons";
import { Face, useKidPhotos } from "./media";
import { AddButton } from "./HomeParts";

/**
 * 받은함(v2). 12/18 성주: 한 줄 = 아이 이름 · 종류(문의/상담/민원) · 요약 + 상태 하나, 오른쪽 '>'. 기한·보낸 분은 쓰지 않는다.
 * 데이터: GET /cards?filter=needs_review|in_progress|done (CardItem). 긴급(is_urgent)이 맨 위. 20건씩, 'N건 더 보기'.
 */
type CardItem = { id: string; status: string; status_label: string; child_name: string | null; request_type: string | null; title: string; is_urgent: boolean };
type CardList = { items: CardItem[]; total: number; counts?: Record<string, number> };
const KIND: Record<string, { label: string; style?: React.CSSProperties }> = {
  inquiry: { label: "문의" },
  consult: { label: "상담", style: { background: "var(--lav-tint)", color: "var(--lav)" } },
  consultation: { label: "상담", style: { background: "var(--lav-tint)", color: "var(--lav)" } },
  complaint: { label: "민원", style: { background: "#FDECEC", color: "#B42318" } },
};
const TABS = [
  { k: "needs_review", label: "확인 필요", tone: { color: "var(--blue)" } },
  { k: "in_progress", label: "진행 중", tone: { color: "var(--ink2)" } },
  { k: "done", label: "끝남", tone: { color: "var(--ink3)" } },
] as const;
type Tab = (typeof TABS)[number]["k"];
const PAGE = 20;
const EMPTY: Record<Tab, [string, string]> = {
  needs_review: ["확인할 글이 없어요", "새 문의가 오면 답변 AI가 초안을 써서 여기에 올려요."],
  in_progress: ["진행 중인 글이 없어요", ""],
  done: ["끝난 글이 없어요", ""],
};

export default function InboxV2() {
  /* 12/21: 받은함 = [보호자 요청](보호자가 보낸 글) | [AI 요청](AI가 사람 확인을 넘긴 것, 팀 검토함과 같은 데이터) */
  const [sp, setSp] = useSearchParams();
  const ai = sp.get("tab") === "ai";
  const reviews = useReviewList();
  const aiN = reviews.data?.filter((r) => r.allowed_actions.length).length ?? 0;
  const [tab, setTab] = useState<Tab>("needs_review");
  const [size, setSize] = useState(PAGE);
  const q = useQuery({ queryKey: ["v2-inbox", tab, size], queryFn: () => api<CardList>(`/api/v1/cards?filter=${tab}&size=${size}`), placeholderData: keepPreviousData });
  const list = [...(q.data?.items ?? [])].sort((x, y) => Number(y.is_urgent) - Number(x.is_urgent));
  const photoOf = useKidPhotos();
  const tone = TABS.find((t) => t.k === tab)!.tone;
  const total = q.data?.total ?? 0;
  return (
    <>
      <header className="hd"><div className="f1"><h1>받은함</h1></div><div className="acts"><AddButton /></div></header>
      <div style={{ padding: "0 16px 10px" }}>
        <div role="tablist" aria-label="받은함 종류" style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 4, padding: 4, borderRadius: 14, background: "var(--fill2)" }}>
          {([["", "보호자 요청", q.data?.counts?.needs_review], ["ai", "AI 요청", aiN]] as const).map(([k, label, n]) => {
            const on = ai === !!k;
            return (
              <button key={label} type="button" role="tab" aria-selected={on} onClick={() => setSp(k ? { tab: k } : {}, { replace: true })}
                style={{ padding: "8px 0", borderRadius: 10, background: on ? "var(--card)" : "transparent", boxShadow: on ? "var(--shadow)" : "none", color: "var(--ink)", fontSize: 14, fontWeight: 700 }}>
                {label}{n ? <b className="num" style={{ marginLeft: 6, color: "var(--blue)" }}>{n}</b> : null}
              </button>
            );
          })}
        </div>
      </div>
      {ai ? <main className="main" style={{ paddingTop: 4 }}><ReviewsV2 /></main> : <>
      <div className="under" role="tablist">
        {TABS.map((t) => (
          <button key={t.k} type="button" role="tab" aria-selected={tab === t.k} className={tab === t.k ? "on" : ""} onClick={() => { setTab(t.k); setSize(PAGE); }}>
            {t.label} {q.data?.counts?.[t.k] != null && <b className="num">{q.data.counts[t.k]}</b>}
          </button>
        ))}
      </div>
      <main className="main" style={{ paddingTop: 14 }}>
        {q.isError ? (
          <Empty title="받은함을 불러오지 못했어요" sub="잠시 뒤 다시 열어 주세요." />
        ) : !q.isLoading && !list.length ? (
          <Empty title={EMPTY[tab][0]} sub={EMPTY[tab][1]} />
        ) : (
          <section className="card flush">
            <div className="list">
              {list.map((i) => {
                const k = KIND[i.request_type ?? ""] ?? KIND.inquiry;
                const name = i.child_name ?? "";
                return (
                  <Link key={i.id} to={`/teacher/inbox/${i.id}`} className="li" style={{ alignItems: "flex-start", paddingBlock: 12 }}>
                    <span style={{ marginTop: 2 }}><Face name={name || "?"} photo={photoOf(name)} /></span>
                    <div className="f1" style={{ minWidth: 0 }}>
                      <p className="t" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                        {name}
                        {i.is_urgent ? <span style={{ background: "#FF8086", color: "var(--navy)", borderRadius: 999, padding: "1px 7px", fontSize: 11, fontWeight: 800 }}>긴급</span> : <span className="chip" style={k.style}>{k.label}</span>}
                      </p>
                      <p className="m" style={{ color: "var(--ink)", fontSize: 14, marginTop: 4, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{i.title}</p>
                    </div>
                    <span style={{ fontSize: 13, fontWeight: 700, whiteSpace: "nowrap", marginTop: 3, ...tone }}>{i.status_label}</span>
                    <span className="chev" style={{ marginTop: 2 }}><Chev /></span>
                  </Link>
                );
              })}
            </div>
            {total > list.length && (
              <button type="button" className="li" style={{ justifyContent: "center", color: "var(--blue)", fontWeight: 700, width: "100%" }} onClick={() => setSize((v) => v + PAGE)}>
                {Math.min(PAGE, total - list.length)}건 더 보기
              </button>
            )}
          </section>
        )}
      </main>
      </>}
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
