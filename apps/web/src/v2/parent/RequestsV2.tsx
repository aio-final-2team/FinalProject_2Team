/* 학부모 v2 · 요청 탭 = 보낸 요청의 현황 보기(P6 목록, 상세는 팀 흐름). 요청을 새로 보내는 곳은 '묻고 전하기'(12/22 성주). */
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { TYPE_LABEL, useRequest, type RequestSummary } from "@/api/requests";
import { RequestThread } from "@/features/parent/RequestDetailPage";
import { Ic, Top } from "./ParentV2Layout";
import { useTodayRequests, when } from "./data";
import { term } from "@/domain/wording";
import { noMd } from "@/domain/notes";
import { ReqLine, statusKind, typeIcon } from "./Todo";
import { BState } from "./BState";

/* 12/22 성주: 투약·귀가는 요청 탭에서 빼고 홈 '오늘 확인할 일'에서 본다(고치기·취소는 그 칸을 눌러 상세에서) */
const TYPES = ["inquiry", "consultation", "complaint"] as const;
const CARE = new Set(["medication", "pickup"]);

export function RequestsV2() {
  const { reqs, items: mixed } = useTodayRequests();
  const all = mixed.filter((r) => !CARE.has(r.type));
  const [more, setMore] = useState({ mine: false, wait: false, past: false });
  const [type, setType] = useState<string>("all");
  const kinds = TYPES.filter((t) => all.some((r) => r.type === t));
  const items = type === "all" ? all : all.filter((r) => r.type === type);
  /* 12/22 성주 A안: 내가 할 일 / 선생님이 보고 있어요 / 지난 기록(접기). 문의 답변 도착은 읽기만 하면 되므로 지난 기록.
     할 일 자체(시간 고르기 등)는 요청 대화 안에서 한다. 여기서는 그 대화로 데려가기만 한다 */
  const answered = (r: RequestSummary) => r.type === "inquiry" && r.status === "sent_or_booked";
  const mine = items.filter((r) => statusKind(r) === "me");
  const wait = items.filter((r) => statusKind(r) === "wait" && !answered(r));
  const past = items.filter((r) => statusKind(r) === "done" || statusKind(r) === "off" || (statusKind(r) === "wait" && answered(r)));
  const open = (k: keyof typeof more) => setMore((m) => ({ ...m, [k]: true }));
  const MINE_N = 3, WAIT_N = 5;
  return (
    <>
      <Top title="내 요청" sub="선생님께 보낸 요청과 진행 상황" />
      <main className="body">
        {reqs.isPending ? <div className="skel" /> : reqs.isError ? (
          <BState face="sorry"><h3>요청을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => reqs.refetch()}>다시 불러오기</button></BState>
        ) : all.length === 0 ? (
          <BState face="guide"><h3>아직 보낸 요청이 없어요</h3><p className="muted">상담·문의·민원은 묻고 전하기에서 말하면 선생님께 정리해 전해요.</p></BState>
        ) : (
          <>
            {kinds.length > 1 && (
              <div className="under" role="tablist" aria-label="요청 종류">
                {[{ k: "all", l: "전체" }, ...kinds.map((k) => ({ k, l: TYPE_LABEL[k] }))].map(({ k, l }) => <button key={k} type="button" role="tab" className={type === k ? "on" : ""} aria-selected={type === k} onClick={() => setType(k)}>{l}</button>)}
              </div>
            )}
            {mine.length > 0 && (
              <section className="grp" aria-labelledby="rq-mine">
                <h2 className="sec" id="rq-mine">내가 할 일 <span className="n">{mine.length}</span></h2>
                <div className="card rlist mine">
                  {(more.mine ? mine : mine.slice(0, MINE_N)).map((r) => (
                    <Link key={r.id} className="rrow" to={`/parent/requests/${r.id}`}>
                      <span className="ric act" aria-hidden="true">{typeIcon(r.type)}</span>
                      <span className="rmain"><span className="rwhen">{term(r.next_action!)} · {when(r.updated_at)}</span><b>{noMd(r.title ?? `${TYPE_LABEL[r.type] ?? ""} 요청`)}</b></span>
                      <span className="rgo">대화 열기</span>
                    </Link>
                  ))}
                  {!more.mine && mine.length > MINE_N && <button type="button" className="rmore" onClick={() => open("mine")}>{mine.length - MINE_N}건 더 보기</button>}
                </div>
              </section>
            )}
            {wait.length > 0 && (
              <section className="grp" aria-labelledby="rq-wait">
                <h2 className="sec" id="rq-wait">선생님이 보고 있어요 <span className="n">{wait.length}</span><span className="hint">따로 하실 일은 없어요</span></h2>
                <div className="card rlist">
                  {(more.wait ? wait : wait.slice(0, WAIT_N)).map((r) => <ReqLine key={r.id} r={r} />)}
                  {!more.wait && wait.length > WAIT_N && <button type="button" className="rmore" onClick={() => open("wait")}>{wait.length - WAIT_N}건 더 보기</button>}
                </div>
              </section>
            )}
            {past.length > 0 && (more.past ? (
              <section className="grp" aria-labelledby="rq-past"><h2 className="sec" id="rq-past">지난 기록</h2><div className="card rlist">{past.map((r) => <ReqLine key={r.id} r={r} />)}</div></section>
            ) : (
              <button type="button" className="fold" onClick={() => open("past")}><span>지난 기록 {past.length}건</span>{Ic.chev}</button>
            ))}
            {items.length === 0 && <p className="small" style={{ textAlign: "center" }}>이 종류의 요청은 없어요.</p>}
          </>
        )}
      </main>
    </>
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

