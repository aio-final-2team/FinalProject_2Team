import { useState } from "react";
import { Link, Navigate, useLocation, useParams } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/client";
import { useCardsOf, useReviewList, useStaffReviews, type ReviewAction, type StaffReview } from "@/api/reviews";
import { eventConflictLines, holdMessages, original, reasonText } from "@/features/reviews/ReviewsPage";
import { MissingHint } from "@/features/notes/MissingFields";
import { Chev } from "./Icons";
import { LoadFail } from "./OnState";
import { useSheetBack } from "@/components/useSheetBack";
import { Preparation } from "./Preparation";
import { reviewActions, togetherLine } from "./cardState";
import { useSheetDrag } from "./useSheetDrag";

const WORK: Record<string, string> = {
  inquiry: "문의", consultation: "상담", complaint: "민원", pickup: "하원", medication: "투약",
  photo: "사진", daily_note: "알림장", consult_prep: "상담 준비", consult_summary: "상담 기록",
  event_check: "일정", correction: "정정 안내",
};
export const ACTION: Record<ReviewAction, { label: string; done: string }> = {
  confirm: { label: "확인하고 계속", done: "확인했어요. 이어서 처리할 수 있어요." },
  recheck: { label: "AI에게 다시 점검 요청", done: "AI에게 다시 점검하도록 요청했어요." },
  create_followup: { label: "후속 요청 만들기", done: "후속 요청을 만들었어요." },
};
/** 확인을 남겨도 다른 보류가 남은 일은 목록에서 빠지지 않는다(서버 규칙). 끝난 것처럼 말하지 않는다 */
export const STAYS = "확인했어요. 아직 풀리지 않은 것이 있어 남아 있어요. 원래 화면에서 이어서 처리해 주세요.";
export const heading = (r: StaffReview) => {
  const work = r.kind === "consult_slots" ? "상담 시간" : WORK[r.target.work_type] ?? "확인할 일";
  return r.child_name ? r.child_name + " · " + work : work;
};
/** 홈 한 줄: 누구의 무슨 일인지. 서버가 준 종류와 이유로 알 수 있는 만큼만 적는다 */
export const reviewLine = (r: StaffReview, type?: string | null) => {
  /* 후속 요청을 만들 수 있다는 것은 글의 종류와 다른 부탁이 섞였다는 뜻이다(서버 followup_allowed) */
  if (r.allowed_actions.includes("create_followup")) return `${r.child_name || "보호자"} ${togetherLine(type, r.target.work_type)}`;
  if (r.target.work_type === "daily_note" && r.hold_codes?.includes("H5")) return "쓸 기록이 없어요";
  const why = !r.child_name && holdMessages(r)[0];
  return why ? why.replace(/\.$/, "") : `${heading(r).replace(" · ", " ")} 확인`;
};
/** 목록 둘째 줄. 정정 안내가 여럿이면 무슨 행사인지 글 앞부분으로 가른다 */
export const rowLine = (r: StaffReview) => (r.target.work_type === "correction" && r.request_preview) || reasonText(r);
const workLink = (r: StaffReview) => original("teacher", r)?.to ?? null;

/** 사진마다 같은 상태가 반복되면 상태별 장수로 묶는다. 다른 형식은 원문을 그대로 보인다. */
function compactPhotoLines(text: string): string {
  const lines = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const states = lines.map((line) => /^사진 \d+\s*[—–-]\s*(.+)$/.exec(line)?.[1]);
  if (!states.some(Boolean)) return text;
  const counts = new Map<string, number>();
  states.forEach((state) => { if (state) counts.set(state, (counts.get(state) ?? 0) + 1); });
  return [...[...counts].map(([state, count]) => `사진 ${count}장: ${state}`),
    ...lines.filter((_, i) => !states[i])].join("\n");
}
export const reviewPreview = (r: StaffReview): string | null => {
  const text = r.request_text ?? r.request_preview;
  return text ? r.target.work_type === "photo" ? compactPhotoLines(text) : text : null;
};

export function reviewReason(r: StaffReview): string {
  if (r.target.work_type !== "photo" || !r.reason_note) return reasonText(r);
  const compacted = compactPhotoLines(r.reason_note);
  if (compacted === r.reason_note) return reasonText(r);
  return [compacted, ...holdMessages(r)].join("\n");
}

/** 서버가 같은 관찰 문장을 여러 번 담아도 화면에서는 한 번만 보여 준다. */
export function uniquePreparationLines(lines: string[]): string[] {
  const seen = new Set<string>();
  return lines.flatMap((text) => text.split(/\r?\n/).map((line) => line.trim()).filter((line) => {
    if (!line || seen.has(line)) return false;
    seen.add(line);
    return true;
  }));
}

/** '확인을 기다리는 일' 목록은 없앴다(12/28 성주: 한 가지 일은 한 화면에서만). 옛 주소는 그 일을 하는 곳으로 보낸다 */
export function ReviewRedirect() {
  const { reviewId } = useParams();
  const { state } = useLocation();
  const id = reviewId ?? (state as { reviewId?: string } | null)?.reviewId;
  const list = useReviewList(id ? undefined : false);
  const r = list.data?.find((x) => x.id === id);
  const mixed = r?.allowed_actions.includes("create_followup") ? r.target.source_id : undefined;
  const cards = useCardsOf(mixed ? [mixed] : []);
  if (id && (list.isPending || (mixed && cards.isLoading))) return <p className="fn">불러오고 있어요.</p>;
  const card = r?.target.card_id ?? (mixed && cards.data?.get(mixed)?.id);
  const to = !r ? "/teacher/home" : card ? (r.kind === "daily_note" ? "/teacher/notes/check" : `/teacher/inbox/${card}`) : `/teacher/home?review=${r.id}`;
  return <Navigate to={to} replace />;
}

/** 같은 줄에 화면에서 할 일도 있을 때, 그 화면으로 가는 줄. 드문 확인이 가려지지 않게 창에서 함께 고른다 */
type Also = { place: string; line: string; to: string };

/** 처리하는 화면에 단추가 없는 드문 확인은 홈의 그 줄에서 아래 창으로 끝낸다. 여러 건이면 창 안에서 고른다 */
export default function ReviewSheet({ ids, also, onClose }: { ids: string[]; also?: Also; onClose: () => void }) {
  useSheetBack(true, onClose);
  const sc = useSheetDrag(onClose);
  const [reviewId, setReviewId] = useState(ids.length === 1 && !also ? ids[0] : "");
  return (
    <>
      <div className="scrim" onClick={() => void sc.close()} />
      <div className="sheet" role="dialog" aria-modal="true" aria-label="선생님 확인" style={{ maxHeight: "88%", overflow: "auto" }}>
        {sc.grab}
        <ReviewDetail ids={ids} also={also} reviewId={reviewId} onPick={setReviewId} onClose={() => void sc.close()} />
      </div>
    </>
  );
}

/** 정정 글은 초안이라 저절로 나가지 않는다. 확인만 누르고 보낸 줄 알지 않게 말하고, 옮겨 적기 쉽게 복사를 둔다 */
export function CorrectionCopy({ text }: { text: string }) {
  const [said, setSaid] = useState("");
  return (
    <>
      <p className="fn">보호자에게 저절로 보내지 않아요. 알려야 하면 글을 복사해 알림장에 붙여 주세요.</p>
      <button type="button" className="btn sm gray" disabled={!text} onClick={() => {
        void Promise.resolve().then(() => navigator.clipboard.writeText(text))
          .then(() => setSaid("복사했어요."), () => setSaid("복사하지 못했어요. 글을 길게 눌러 복사해 주세요."));
      }}>글 복사</button>
      {said && <p className="fn" role="status">{said}</p>}
    </>
  );
}

function ReviewDetail({ ids, also, reviewId, onPick, onClose }: { ids: string[]; also?: Also; reviewId: string; onPick: (id: string) => void; onClose: () => void }) {
  const { list, decide } = useStaffReviews();
  const qc = useQueryClient();
  const [done, setDone] = useState("");
  const [last, setLast] = useState("");
  const rows = (list.data ?? []).filter((r) => ids.includes(r.id));
  const item = reviewId ? rows.find((r) => r.id === reviewId) : undefined;

  function act(r: StaffReview, action: ReviewAction) {
    decide.mutate({ id: r.id, version: r.version, action }, {
      onSuccess: () => {
        setDone(ACTION[action].done);
        setLast(r.id);
        if (action === "create_followup") void qc.invalidateQueries();
      },
      onError: (e) => { setLast(r.id); setDone(e instanceof ApiError && e.status < 500 && e.message ? e.message : "처리하지 못했어요. 다시 눌러 주세요."); },
    });
  }

  if (list.isError) return <LoadFail title="확인할 일을 불러오지 못했어요" onRetry={() => void list.refetch()} />;
  if (list.isPending) return <p className="fn">확인할 일을 불러오는 중이에요.</p>;
  if (!reviewId) {
    if (!rows.length && !also) return <p className="hl">모두 확인했어요.</p>;
    return (
      <section className="card flush" aria-label="확인할 일">
        <div className="list">
          {also && (
            <Link to={also.to} replace className="li" style={{ gap: 10, minHeight: 64 }}>
              <div className="f1" style={{ minWidth: 0 }}><p className="t">{also.line}</p><p className="m">{also.place}에서 볼 수 있어요</p></div>
              <span className="chev"><Chev /></span>
            </Link>
          )}
          {rows.map((r) => (
            <button key={r.id} type="button" className="li" style={{ gap: 10, minHeight: 64, width: "100%", textAlign: "left" }} onClick={() => onPick(r.id)}>
              <div className="f1" style={{ minWidth: 0 }}>
                <p className="t">{heading(r)}</p>
                <p className="m" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{rowLine(r)}</p>
              </div>
              {!r.allowed_actions.length && <span className="cap">다른 담당</span>}
              <span className="chev"><Chev /></span>
            </button>
          ))}
        </div>
      </section>
    );
  }
  if (!item) return (
    <section className="card">
      <p className="hl">{last === reviewId ? done : "목록에서 찾을 수 없는 항목이에요."}</p>
      {rows.length > 0 ? <button type="button" className="btn gray" onClick={() => onPick("")}>남은 확인 보기</button> : <button type="button" className="btn gray" onClick={onClose}>닫기</button>}
    </section>
  );

  const go = workLink(item);
  const conflicts = eventConflictLines(item);
  const label = original("teacher", item)?.label ?? "업무";
  const preview = reviewPreview(item);
  const preparationRows = item.preparation && ([
    ["이전 상담", uniquePreparationLines(item.preparation.summaries)],
    ["요즘 관찰", uniquePreparationLines(item.preparation.observations)],
  ] as const);
  const actedThisVersion = decide.isSuccess && decide.variables.id === item.id && decide.variables.version === item.version;
  const actions = (actedThisVersion ? [] : reviewActions(item)).filter((a) => Object.hasOwn(ACTION, a))
    .sort((a, b) => Number(b === "create_followup") - Number(a === "create_followup"));
  return (
    <section className="card" aria-label={heading(item)} style={{ gap: 14 }}>
      <div>
        <h2 className="hl">{heading(item)}</h2>
        {preview && <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", marginTop: 8 }}>{preview}</p>}
      </div>
      {item.target.work_type === "consult_prep" && <Preparation sourceId={item.target.source_id} />}
      <p className="fn" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{reviewReason(item)}</p>
      {conflicts.length > 0 && <ul aria-label="일정이 어긋난 까닭" className="fn" style={{ display: "grid", gap: 8 }}>
        {conflicts.map((line, i) => <li key={i}>{line}</li>)}
      </ul>}
      {item.target.work_type === "correction" && item.event_check && (
        <div style={{ display: "grid", gap: 8 }}>
          <p className="cap">{item.event_check.document_title}</p>
          <CorrectionCopy text={item.request_preview ?? ""} />
        </div>
      )}
      {item.target.work_type === "consult_prep" && <MissingHint fields={item.missing_fields} consultation />}
      {preparationRows && preparationRows.map(([label, lines]) => lines.length > 0 && (
        <div key={label}><p className="cap">{label}</p>{lines.map((line, i) =>
          <p key={i} className="fn" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{line}</p>)}</div>
      ))}
      {go && <Link to={go} replace className="btn gray">{label.endsWith("보기") ? label : label + " 열기"} <Chev /></Link>}
      {/* 다시 읽는 중에는 남았는지 모르니 말하지 않는다 */}
      {last === item.id && done && !(done === ACTION.confirm.done && list.isFetching) && <p className="fn" role="status">{done === ACTION.confirm.done ? STAYS : done}</p>}
      {actions.length > 0 ? (
        <div className="row" style={{ gap: 8 }}>
          {actions.map((a, i) => (
            <button key={a} type="button" className={"btn sm f1 " + (i === 0 ? "pri" : "gray")}
              disabled={decide.isPending || list.isFetching} onClick={() => act(item, a)}>{ACTION[a].label}</button>
          ))}
        </div>
      ) : !actedThisVersion && last !== item.id && <p className="fn">다른 담당자가 확인할 차례예요.</p>}
      {actions.includes("create_followup") && <p className="fn">확인만 하면 후속 요청을 만들 수 없어요.</p>}
    </section>
  );
}
