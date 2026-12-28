import { useState } from "react";
import { Link, useParams } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { useStaffReviews, type ReviewAction, type StaffReview } from "@/api/reviews";
import { original, reasonText } from "@/features/reviews/ReviewsPage";
import { MissingHint } from "@/features/notes/MissingFields";
import { Chev } from "./Icons";
import { Empty } from "./InboxV2";
import { LoadFail } from "./OnState";

const WORK: Record<string, string> = {
  inquiry: "문의", consultation: "상담", complaint: "민원", pickup: "하원", medication: "투약",
  photo: "사진", daily_note: "알림장", consult_prep: "상담 준비", consult_summary: "상담 기록",
  event_check: "일정", correction: "정정 안내",
};
const ACTION: Record<ReviewAction, { label: string; done: string }> = {
  confirm: { label: "확인하고 계속", done: "확인했어요. 이어서 처리할 수 있어요." },
  recheck: { label: "AI에게 다시 점검 요청", done: "AI에게 다시 점검하도록 요청했어요." },
  create_followup: { label: "후속 요청 만들기", done: "후속 요청을 만들었어요." },
};
const heading = (r: StaffReview) => {
  const work = r.kind === "consult_slots" ? "상담 시간" : WORK[r.target.work_type] ?? "확인할 일";
  return r.child_name ? r.child_name + " · " + work : work;
};
const workLink = (r: StaffReview) => {
  const go = original("teacher", r);
  if (!go) return null;
  return go.to.startsWith("/teacher/inbox/")
    ? go.to + (go.to.includes("?") ? "&" : "?") + "from=ai"
    : go.to;
};

/** 목록은 길 안내만 하고 서버 검토 결정은 각 항목의 상세에서 한다. */
export default function ReviewsV2() {
  const { reviewId } = useParams();
  const { list, decide } = useStaffReviews();
  const qc = useQueryClient();
  const [done, setDone] = useState("");
  const [last, setLast] = useState("");
  const [consult, setConsult] = useState("");
  const rows = (list.data ?? []).filter((r) => r.target.source_kind !== "daily_note_revision")
    .sort((a, b) => Number(!!b.allowed_actions.length) - Number(!!a.allowed_actions.length));
  const item = reviewId ? rows.find((r) => r.id === reviewId) : undefined;

  function act(r: StaffReview, action: ReviewAction) {
    const card = action === "confirm" && r.kind === "consult_slots" ? r.target.card_id ?? "" : "";
    decide.mutate({ id: r.id, version: r.version, action, consultCard: card || undefined }, {
      onSuccess: () => {
        setDone(ACTION[action].done);
        setLast(r.id);
        setConsult(card);
        if (card) void qc.invalidateQueries({ queryKey: ["v2-card", card] });
      },
      onError: () => setDone("처리하지 못했어요. 다시 불러온 뒤 확인해 주세요."),
    });
  }

  if (list.isError) return <LoadFail title="확인할 일을 불러오지 못했어요" onRetry={() => void list.refetch()} />;
  if (list.isPending) return <p className="fn">확인할 일을 불러오는 중이에요.</p>;
  if (!reviewId) {
    if (!rows.length) return <Empty title="확인할 일이 없어요" />;
    return (
      <section className="card flush" aria-label="확인을 기다리는 일 목록">
        <div className="list">
          {rows.map((r) => (
            <Link key={r.id} to={"/teacher/checks/" + r.id} className="li" style={{ gap: 10, minHeight: 64 }}>
              <div className="f1" style={{ minWidth: 0 }}>
                <p className="t">{heading(r)}</p>
                <p className="m" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{reasonText(r)}</p>
              </div>
              {!r.allowed_actions.length && <span className="cap">다른 담당</span>}
              <span className="chev"><Chev /></span>
            </Link>
          ))}
        </div>
      </section>
    );
  }
  if (!item) return (
    <section className="card">
      <p className="hl">{last === reviewId ? done : "목록에서 찾을 수 없는 항목이에요."}</p>
      {consult && <Link to={"/teacher/inbox/" + consult + "?from=ai"} className="btn pri">상담 이어서 보기</Link>}
      <Link to="/teacher/checks" className="btn gray">목록으로</Link>
    </section>
  );

  const go = workLink(item);
  const actedThisVersion = decide.isSuccess && decide.variables.id === item.id && decide.variables.version === item.version;
  const actions = (actedThisVersion ? [] : item.allowed_actions).filter((a) => Object.hasOwn(ACTION, a))
    .sort((a, b) => Number(b === "create_followup") - Number(a === "create_followup"));
  return (
    <section className="card" aria-label={heading(item)} style={{ gap: 14 }}>
      <div>
        <h2 className="hl">{heading(item)}</h2>
        {item.request_preview && <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", marginTop: 8 }}>{item.request_preview}</p>}
      </div>
      <p className="fn" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{reasonText(item)}</p>
      {item.event_check && (
        <div>
          <p className="cap">{item.event_check.document_title}</p>
          {item.event_check.conflicts.map((c, i) => <p key={i} className="fn">
            {c.kind === "weekday" ? c.date + ": 통신문 " + c.written + "요일, 실제 " + c.weekday + "요일"
              : c.kind === "date" ? "일정 자료의 날짜: " + (c.dates ?? []).join(", ") : "통신문의 날짜를 확인해 주세요."}
          </p>)}
        </div>
      )}
      {item.target.work_type === "consult_prep" && <MissingHint fields={item.missing_fields} consultation />}
      {item.preparation && ([
        ["이전 상담", item.preparation.summaries],
        ["요즘 관찰", item.preparation.observations],
      ] as const).map(([label, lines]) => lines.length > 0 && (
        <div key={label}><p className="cap">{label}</p>{lines.map((line, i) =>
          <p key={i} className="fn" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{line}</p>)}</div>
      ))}
      {go && <Link to={go} className="btn gray">{original("teacher", item)?.label ?? "업무"} 열기 <Chev /></Link>}
      {last === item.id && done && <p className="fn" role="status">{done}</p>}
      {consult && last === item.id && <Link to={"/teacher/inbox/" + consult + "?from=ai"} className="btn pri">상담 이어서 보기</Link>}
      {actions.length > 0 ? (
        <div className="row" style={{ gap: 8 }}>
          {actions.map((a, i) => (
            <button key={a} type="button" className={"btn sm f1 " + (i === 0 ? "pri" : "gray")}
              disabled={decide.isPending || list.isFetching} onClick={() => act(item, a)}>{ACTION[a].label}</button>
          ))}
        </div>
      ) : !actedThisVersion && <p className="fn">다른 담당자가 확인할 차례예요.</p>}
      {actions.includes("create_followup") && <p className="fn">확인만 하면 후속 요청을 만들 수 없어요.</p>}
    </section>
  );
}
