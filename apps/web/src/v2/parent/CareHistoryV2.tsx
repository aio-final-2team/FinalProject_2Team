import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "@/api/client";
import type { RequestSummary } from "@/api/requests";
import { term } from "@/domain/wording";
import { BackTop, Ic } from "./ParentV2Layout";
import { when } from "./data";

type Page = { items: RequestSummary[]; total: number };

/** 요청 탭과 분리한 투약·귀가 기록. 목록 API는 모든 종류를 반환하므로 마지막 페이지까지 읽는다. */
async function careHistory() {
  const items: RequestSummary[] = [];
  for (let page = 1; ; page += 1) {
    const result = await api<Page>(`/api/v1/requests?page=${page}&size=100`);
    items.push(...result.items.filter((item) => item.type === "medication" || item.type === "pickup"));
    if (result.items.length === 0 || page * 100 >= result.total) return items;
  }
}

export default function CareHistoryV2() {
  const history = useQuery({ queryKey: ["parent-care-history"], queryFn: careHistory });
  return (
    <>
      <BackTop to="/parent/all" label="전체" title="투약·귀가 기록" />
      <main className="body">
        {history.isPending ? <div className="skel" /> : history.isError ? (
          <div className="card"><h3>기록을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => void history.refetch()}>다시 불러오기</button></div>
        ) : history.data.length === 0 ? (
          <div className="card"><h3>투약·귀가 기록이 없어요</h3><p className="muted">오늘 요청은 홈의 하원·투약 칸에서도 볼 수 있어요.</p></div>
        ) : (
          <section className="grp">
            <p className="sec">보낸 요청 {history.data.length}건</p>
            <div className="card rlist">
              {history.data.map((item) => (
                <Link key={item.id} className="rrow" to={`/parent/requests/${item.id}?from=care-history`}>
                  <span className={`ric t-${item.type}`} aria-hidden="true">{item.type === "pickup" ? Ic.tPickup : Ic.tMed}</span>
                  <span className="rmain">
                    <span className="rst">{term(item.status_label)} · {when(item.updated_at)}</span>
                    <b>{item.title || `${item.type === "pickup" ? "하원" : "투약"} 요청`}</b>
                  </span>
                  {Ic.chev}
                </Link>
              ))}
            </div>
          </section>
        )}
      </main>
    </>
  );
}
