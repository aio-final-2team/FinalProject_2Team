/* 학부모 상담 목록. */
import { useState } from "react";
import { Link } from "react-router";
import { noMd } from "@/domain/notes";
import { isClosedRequest } from "@/domain/status";
import { BackTop, Ic } from "./ParentV2Layout";
import { hm, useBookedConsults, useTodayBooking, useTodayRequests } from "./data";
import { untilLine } from "./consultTime";
import { ConsultLine, useKidPrefix } from "./Todo";
import { BState } from "./BState";

export function ConsultV2() {
  const { items, reqs, consult } = useTodayRequests();
  const kid = useKidPrefix();
  const today = useTodayBooking(consult?.id);
  const [more, setMore] = useState(false);
  const list = items.filter((r) => r.type === "consultation" && r.id !== today?.requestId);
  const done = (r: (typeof list)[number]) => r.is_closed ?? isClosedRequest(r.status);
  const todo = list.filter((r) => !done(r) && !!r.next_action);
  /* 12/24 #740: 가까운 시각이 먼저, 시각이 지난 상담은 지난 상담으로 */
  const { coming: booked, isOver, start } = useBookedConsults(list);
  const waiting = list.filter((r) => !done(r) && !r.next_action && r.status !== "sent_or_booked");
  const past = list.filter((r) => done(r) || isOver(r.id));
  /* 12/22 점검: 다른 화면과 같은 상태 칩 한 줄 */
  const rows = (rs: typeof list, to: (r: (typeof list)[number]) => string, showWhen = false) => <div className="card rlist">{rs.map((r) => <ConsultLine key={r.id} r={r} to={to(r)} showWhen={showWhen} start={start(r.id)} over={isOver(r.id)} calm />)}</div>;
  const toReq = (r: (typeof list)[number]) => `/parent/requests/${r.id}`;
  return (
    <>
      <BackTop to="/parent/all" label="전체" title="상담" />
      <main className="body">
        {today && (
          <Link className="ctoday" to={`/parent/consultations/${today.requestId}/room`}>
            <span className="ctoday-when">{kid(today.childName)}오늘 {hm(today.booking.period.start)} ~ {hm(today.booking.period.end)}{today.booking.mode !== "video" && today.booking.room ? ` · ${today.booking.room}` : ""}</span>
            <b>{noMd(today.title ?? "선생님과 상담")}</b>
            <span>{today.left > 0 ? `${untilLine(today.left)} 뒤 시작해요` : "지금 상담 시간이에요"}</span>
            <span className="ctoday-go">들어가기 전에 확인하기</span>
          </Link>
        )}
        {reqs.isPending ? <div className="skel" /> : reqs.isError ? (
          /* #681 태웅님 2번: 못 불러왔을 때 "진행 중인 상담이 없어요"로 보이지 않게, 요청 화면과 같은 안내 */
          <BState face="sorry"><h3>상담을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => reqs.refetch()}>다시 불러오기</button></BState>
        ) : (
          <>
            {todo.length > 0 && <section className="grp" aria-labelledby="cs-todo"><h2 className="sec" id="cs-todo">할 일</h2>{rows(todo, toReq, true)}</section>}
            {booked.length > 0 && <section className="grp" aria-labelledby="cs-booked"><h2 className="sec" id="cs-booked">예정</h2>{rows(booked, (r) => `/parent/consultations/${r.id}/room`)}</section>}
            {waiting.length > 0 && <section className="grp" aria-labelledby="cs-wait"><h2 className="sec" id="cs-wait">선생님 확인 중</h2>{rows(waiting, toReq, true)}</section>}
            {!today && !todo.length && !booked.length && !waiting.length && <BState face="guide"><h3>진행 중인 상담이 없어요</h3><p className="muted">상담하고 싶은 내용을 보내 주세요. 고를 수 있는 시간이 나오면 알려 드려요.</p></BState>}
            {past.length > 0 && (more
              ? <section className="grp" aria-labelledby="cs-past"><h2 className="sec" id="cs-past">지난 상담</h2>{rows(past, toReq, true)}</section>
              : <button type="button" className="fold" onClick={() => setMore(true)}><span>지난 상담 {past.length}건</span>{Ic.chev}</button>)}
            <Link className="fold" to="/parent/buddy?type=consultation"><span>묻고 전하기에서 상담 신청</span>{Ic.chev}</Link>
          </>
        )}
      </main>
    </>
  );
}
