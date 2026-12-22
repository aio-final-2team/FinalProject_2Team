/* 학부모 v2 · 요청 탭 = 보낸 요청의 현황 보기(P6 목록, 상세는 팀 흐름). 요청을 새로 보내는 곳은 '묻고 전하기'(12/22 성주). */
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { TYPE_LABEL, useRequest, type RequestSummary } from "@/api/requests";
import { kstDate, kstDay } from "@/api/staff";
import { term } from "@/domain/wording";
import { RequestThread } from "@/features/parent/RequestDetailPage";
import { Ic, Top } from "./ParentV2Layout";
import { isOpen, useTodayRequests, when } from "./data";

const TYPE_IC: Record<string, keyof typeof Ic> = { inquiry: "tInquiry", consultation: "tConsult", complaint: "tComplaint", medication: "tMed", pickup: "tPickup" };
/* 12/22 성주: 투약·귀가는 요청 탭에서 빼고 홈 '오늘 확인할 일'에서 본다(고치기·취소는 그 칸을 눌러 상세에서) */
const TYPES = ["inquiry", "consultation", "complaint"] as const;
const CARE = new Set(["medication", "pickup"]);

export function RequestsV2() {
  const { reqs, items: mixed } = useTodayRequests();
  const all = mixed.filter((r) => !CARE.has(r.type));
  const [more, setMore] = useState(false);
  const [type, setType] = useState<string>("all");
  const kinds = TYPES.filter((t) => all.some((r) => r.type === t));
  const items = type === "all" ? all : all.filter((r) => r.type === type);
  const open = items.filter(isOpen);
  const today = items.filter((r) => !isOpen(r) && kstDay(r.updated_at) === kstDate(0));
  const past = items.filter((r) => !isOpen(r) && kstDay(r.updated_at) !== kstDate(0));
  const list = (rs: RequestSummary[]) => <div className="card rlist">{rs.map((r) => <ReqRow key={r.id} r={r} />)}</div>;
  return (
    <>
      <Top title="내 요청" sub="선생님께 보낸 요청과 진행 상황" />
      <main className="body">
        {reqs.isPending ? <div className="skel" /> : reqs.isError ? (
          <div className="card"><h3>요청을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => reqs.refetch()}>다시 불러오기</button></div>
        ) : all.length === 0 ? (
          <div className="card"><h3>아직 보낸 요청이 없어요</h3><p className="muted">상담·문의·민원은 묻고 전하기에서 말하면 선생님께 정리해 전해요.</p></div>
        ) : (
          <>
            {kinds.length > 1 && (
              <div className="under" role="tablist" aria-label="요청 종류">
                {[{ k: "all", l: "전체" }, ...kinds.map((k) => ({ k, l: TYPE_LABEL[k] }))].map(({ k, l }) => <button key={k} type="button" role="tab" className={type === k ? "on" : ""} aria-selected={type === k} onClick={() => setType(k)}>{l}</button>)}
              </div>
            )}
            {open.length > 0 && <section className="grp"><p className="sec">진행 중 {open.length}</p>{list(open)}</section>}
            {today.length > 0 && <section className="grp"><p className="sec">오늘 끝난 것</p>{list(today)}</section>}
            {past.length > 0 && (more ? (
              <section className="grp"><p className="sec">지난 요청</p>{list(past)}</section>
            ) : (
              <button type="button" className="fold" onClick={() => setMore(true)}><span>지난 요청 {past.length}건</span>{Ic.chev}</button>
            ))}
            {items.length === 0 && <p className="small" style={{ textAlign: "center" }}>이 종류의 요청은 없어요.</p>}
          </>
        )}
      </main>
    </>
  );
}

/** 한 줄 요청: 종류 아이콘 · 상태(할 일이면 블루) · 제목 · 시간 */
function ReqRow({ r }: { r: RequestSummary }) {
  const act = !!r.next_action && isOpen(r);
  const done = r.status === "completed";
  return (
    <Link className="rrow" to={`/parent/requests/${r.id}`}>
      <span className={`ric t-${r.type}`} aria-hidden="true">{Ic[TYPE_IC[r.type] ?? "tInquiry"]}</span>
      <span className="rmain">
        <span className="rst"><span className={act ? "act" : done ? "done" : ""}>{term(act ? r.next_action! : r.status_label)}</span> · {when(r.updated_at)}</span>
        <b>{r.title ?? `${TYPE_LABEL[r.type] ?? ""} 요청`}</b>
      </span>
      {Ic.chev}
    </Link>
  );
}


/** 요청 상세 = 현황 보기(12/22 성주: 팀 서버 흐름). 위에 단계 막대(접수 → 선생님 확인 → 답변 → 완료), 아래는 그 요청의 대화.
 *  팀 RequestThread를 그대로 쓴다. 요청을 새로 보내는 곳은 가운데 '묻고 전하기' 하나뿐이다. */
export function RequestDetailV2() {
  const { requestId = "" } = useParams();
  const [search] = useSearchParams();
  const fromCareHistory = search.get("from") === "care-history";
  const rd = useRequest(requestId).data;
  const r = rd?.request;
  const care = !!r && CARE.has(r.type);
  const back = care ? (fromCareHistory ? { to: "/parent/all/care-history", label: "투약·귀가 기록" } : { to: "/parent/home", label: "홈" }) : { to: "/parent/requests", label: "요청" };
  const booked = r?.type === "consultation" && !!rd?.consultation?.booking;
  return (
    <div className="teamfit thread detail">
      <RequestThread requestId={requestId} back={back} top={booked ? <Link className="croom" to={`/parent/consultations/${requestId}/room`}>{Ic.video}<span><b>확정된 상담</b>시간·방식 보기, 화상이면 여기서 들어가요</span>{Ic.chev}</Link> : undefined} />
    </div>
  );
}

