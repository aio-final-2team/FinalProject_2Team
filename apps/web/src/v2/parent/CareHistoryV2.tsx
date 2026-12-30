import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { RequestSummary } from "@/api/requests";
import { useState } from "react";
import { BackTop, Ic } from "./ParentV2Layout";
import { isCancelled } from "@/domain/status";
import { ReqLine, splitByStatus } from "./Todo";
import { BState } from "./BState";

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
  const history = useQuery({ queryKey: ["my-requests", "care-history"] /* 요청을 취소하면 같이 다시 읽는다(12/24 #740: 취소하고 돌아와도 진행 중이던 것) */, queryFn: careHistory });
  return (
    <>
      <BackTop to="/parent/all" label="전체" title="하원·투약 기록" />
      <main className="body">
        {history.isPending ? <div className="skel" /> : history.isError ? (
          <BState face="sorry"><h3>기록을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => void history.refetch()}>다시 불러오기</button></BState>
        ) : history.data.length === 0 ? (
          <BState face="guide"><h3>하원·투약 기록이 없어요</h3><p className="muted">오늘 요청은 홈의 하원·투약 칸에서도 볼 수 있어요.</p></BState>
        ) : (
          <CareSections items={history.data} />
        )}
      </main>
    </>
  );
}

/** 12/22 점검: 진행 중 / 지난 기록 / 취소한 요청(접기) */
function CareSections({ items }: { items: RequestSummary[] }) {
  const [more, setMore] = useState(false);
  const groups = splitByStatus(items);
  const { open } = groups;
  const done = [...groups.done, ...groups.off.filter((r) => !isCancelled(r))];
  const off = groups.off.filter(isCancelled);
  const list = (rs: RequestSummary[]) => <div className="card rlist">{rs.map((r) => <ReqLine key={r.id} r={r} to={`/parent/requests/${r.id}?from=care-history`} />)}</div>;
  return (
    <>
      {open.length > 0 && <section className="grp" aria-labelledby="ch-open"><h2 className="sec" id="ch-open">진행 중 <span className="n">{open.length}</span></h2>{list(open)}</section>}
      {done.length > 0 && <section className="grp" aria-labelledby="ch-done"><h2 className="sec" id="ch-done">지난 기록</h2>{list(done)}</section>}
      {off.length > 0 && (more
        ? <section className="grp" aria-labelledby="ch-off"><h2 className="sec" id="ch-off">취소한 요청</h2>{list(off)}</section>
        : <button type="button" className="fold" onClick={() => setMore(true)}><span>취소한 요청 {off.length}건</span>{Ic.chev}</button>)}
    </>
  );
}
