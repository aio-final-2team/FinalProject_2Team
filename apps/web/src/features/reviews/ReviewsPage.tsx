import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useNavigate } from "react-router";
import { ApiError } from "@/api/client";
import { TYPE_LABEL } from "@/api/requests";
import { useReviewConsultations, useStaffReviews, type ReviewAction, type StaffReview } from "@/api/reviews";
import { Button } from "@/components/Button";
import { Icon } from "@/components/Icon";
import { ErrorState, errorText } from "@/components/QueryState";
import { ScreenTop } from "@/components/ScreenTop";
import { SkeletonRows, StateView } from "@/components/StateView";
import { Pill } from "@/components/Tags";
import { useToast } from "@/components/Toast";
import { MissingHint, MissingNotes } from "@/features/notes/MissingFields";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";

type StaffRole = "teacher" | "director";
const WORK: Record<string, string> = {
  ...TYPE_LABEL, photo: "활동 사진", daily_note: "알림장", consult_prep: "상담 준비",
  consult_summary: "상담 기록", event_check: "행사 일정", correction: "정정 안내",
};
const KIND: Record<StaffReview["kind"], string> = {
  needs_info: "추가 확인", daily_note: "초안 검토", consult_slots: "시간 후보",
  director_report: "보고 내용", consult_summary: "요약 검토", reply_draft: "답장 초안",
};
export const ACTION: Record<ReviewAction, { label: string; done: string }> = {
  confirm: { label: "검토 확인", done: "검토를 확인했어요" },
  recheck: { label: "재점검", done: "다시 점검하도록 요청했어요" },
  create_followup: { label: "후속 요청 만들기", done: "후속 요청을 만들었어요" },
};
// reason은 보류별 "코드 · 사유" 또는 자유 형식이라 그대로 보이지 않는다. 담당이 쓴 까닭은 서버가 가려 준 reason_note로만 보인다.
const REASONS = new Map([
  ["H1", "날짜와 요일이 맞는지 확인해 주세요."],
  ["H2", "AI가 작업을 마치지 못했어요. 다시 점검해 주세요."],
  ["H3", "답변의 근거 자료를 확인해 주세요."],
  ["H4", "사진 공개 동의 여부를 확인해 주세요."],
  ["H5", "알림장에 쓸 활동과 관찰 기록, 돌봄 요청이 비어 있어요."],
  ["H6", "요청의 위험도를 확인해 주세요."],
  ["H7", "AI가 처리할 수 없는 요청이에요. 내용을 확인해 주세요."],
  ["H8", "최종 결정은 담당자가 직접 해 주세요."],
]);
export function holdMessages({ hold_codes = [], risk_level }: Pick<StaffReview, "hold_codes" | "risk_level">) {
  return hold_codes.flatMap((code) => {
    if (code === "H6" && risk_level === "urgent") return ["긴급한 요청이에요. 바로 확인해 주세요."];
    if (code === "H6" && risk_level === "uncertain") return ["AI 판단이 확실하지 않아 선생님 확인이 필요해요"];
    const message = REASONS.get(code);
    return message ? [message] : [];
  });
}

export function reasonText(r: StaffReview) {
  const notes = (r.reason_note ?? "").split("\n").map((line) => line.trim()).filter(Boolean)
    .map((line) => /[.?!]$/.test(line) ? line : `${line}.`);
  return [...new Set([...notes, ...holdMessages(r)])].join(" ") || "선생님 확인이 필요해요";
}

export function title(r: StaffReview, cards: ReturnType<typeof useReviewConsultations>["data"]) {
  if (r.kind === "consult_slots" && r.target.card_id) {
    const card = cards?.get(r.target.card_id);
    if (!card) return `상담 시간 확인 · 카드 ${r.target.card_id.slice(0, 8)}`;
    const who = [card.childName, card.requesterName].filter(Boolean).join(" · ");
    return [who, card.title].filter(Boolean).join(" — ") || "상담 시간 확인";
  }
  const context = [r.child_name, r.request_preview, r.event_check?.document_title].filter(Boolean).join(" — ");
  if (context) return context;
  return `${WORK[r.target.work_type] ?? "업무"} · ${KIND[r.kind] ?? "검토"}`;
}
const inbox = (role: StaffRole, id: string, judge: boolean) => `/${role}/inbox/${id}${judge ? "?filter=judge" : ""}`;
const consultCard = (role: StaffRole, item: StaffReview) =>
  role === "teacher" && item.kind === "consult_slots" ? item.target.card_id ?? undefined : undefined;

// 발송·공개·예약·기록 확정은 각 업무 화면에서만 한다. 요청 ID와 받은함 카드 ID는 다르다.
export function original(role: StaffRole, { target, kind, event_check }: StaffReview) {
  const { work_type: work, daily_note_id: note, card_id: card } = target;
  if (role === "teacher" && (note || work === "daily_note")) {
    return { to: note ? `/teacher/notes/${note}` : "/teacher/notes", label: "알림장" };
  }
  if ((work === "event_check" || work === "correction") && event_check) return { to: role === "director" ? "/director/overview" : "/teacher/calendar", label: role === "director" ? "원 자료에서 확인하기" : "원 일정" };
  if (card) return { to: inbox(role, card, kind === "consult_slots"), label: "받은함에서 보기" };
  if (work === "pickup" || work === "medication") return { to: `/${role}/care`, label: "귀가·투약" };
  if (work === "photo") {
    return role === "teacher" && SHOW_OPTIONAL_FEATURES
      ? { to: "/teacher/photos", label: "활동 사진" }
      : { to: `/${role}/class-consents`, label: "보호자 동의 현황" };
  }
  if (work === "event_check" && role === "teacher") return { to: "/teacher/calendar", label: "원 일정" };
  // 검토에는 상담 신청 번호가 없어서 상담 목록에서 고른다.
  if (role === "teacher" && (work === "consult_prep" || work === "consult_summary")) return { to: "/teacher/consults", label: "상담에서 보기" };
  if (target.source_kind === "request") return { to: `/${role}/inbox`, label: "받은함" };
}

export function eventConflictLines(item: StaffReview): string[] {
  if (item.target.work_type !== "event_check" || !item.event_check) return [];
  return item.event_check.conflicts.map((conflict) => conflict.kind === "weekday"
    ? `${conflict.date}: 통신문에는 ${conflict.written}요일, 실제는 ${conflict.weekday}요일이에요.`
    : conflict.kind === "date" ? `일정 자료의 날짜가 달라요: ${conflict.dates?.join(" · ")}` : "통신문의 날짜를 확인해 주세요.");
}

function ReviewDetail({ role, item, heading, busy, pending, onDecide }: {
  role: StaffRole;
  item: StaffReview;
  heading: string;
  busy: boolean;
  pending?: ReviewAction;
  onDecide: (action: ReviewAction) => void;
}) {
  const [reasonOpen, setReasonOpen] = useState(false);
  const link = original(role, item);
  const card = consultCard(role, item);
  const conflicts = eventConflictLines(item);
  const reason = reasonText(item);
  const longReason = reason.length > 280 && item.risk_level !== "urgent";
  const actions: ReviewAction[] = item.allowed_actions.includes("create_followup")
    ? ["create_followup", ...item.allowed_actions.filter((action) => action !== "create_followup")]
    : item.allowed_actions;
  return (
    <article aria-labelledby="review-title" className="min-w-0 rounded-2xl bg-card p-5 shadow-card lg:sticky lg:top-6 lg:col-start-2 lg:p-6">
      <Pill tone={item.allowed_actions.length ? "action" : "wait"}>{item.allowed_actions.length ? "내가 확인할 항목" : "읽기 전용"}</Pill>
      <h2 id="review-title" className="mt-3 text-title2 font-bold [overflow-wrap:anywhere]">{heading}</h2>
      {item.target.work_type === "correction" && item.event_check?.document_id &&
        <p className="mt-3 text-footnote text-ink2 [overflow-wrap:anywhere]">통신문 ID: {item.event_check.document_id}</p>}
      {conflicts.length > 0 && <ul aria-label="일정이 어긋난 까닭" className="mt-3 grid gap-2 text-callout">
        {conflicts.map((line, i) => <li key={i}>{line}</li>)}
      </ul>}
      {card && <p className="mt-3 break-keep text-body">받은함에서 학부모의 상담 요청과 시간 선택 여부를 확인해 주세요.</p>}
      <p id={`review-reason-${item.id}`} className={`mt-3 whitespace-pre-wrap text-callout leading-relaxed text-ink2 [overflow-wrap:anywhere] ${longReason && !reasonOpen ? "line-clamp-4" : ""}`}>{reason}</p>
      {longReason && <button type="button" className="mt-1 flex min-h-11 w-fit items-center text-footnote font-semibold text-accent-ink" aria-expanded={reasonOpen} aria-controls={`review-reason-${item.id}`} onClick={() => setReasonOpen((open) => !open)}>{reasonOpen ? "검토 사유 접기" : "검토 사유 전체 보기"}</button>}
      {role === "teacher" && item.target.work_type === "consult_prep" && <MissingHint fields={item.missing_fields} consultation />}
      {link && (
        <Link className="mt-2 inline-flex min-h-11 items-center gap-1 text-callout font-semibold text-accent-ink" to={link.to}
          state={card ? { reviewCard: card } : undefined}>
          {link.label}<Icon name="chevR" />
        </Link>
      )}
      <div className="mt-4 border-t border-sep pt-4">
        {item.allowed_actions.length ? (
          <>
            <p className="mb-3 break-keep text-footnote text-ink2">
              {item.allowed_actions.includes("create_followup") && "이어서 처리할 업무를 따로 등록하려면 ‘후속 요청 만들기’를 눌러 주세요. "}
              {card ? "학부모가 시간을 고르면 검토를 마친 뒤 받은함에서 확정할 수 있어요." : "검토만으로는 발송이나 확정이 되지 않아요."}
            </p>
            <div className="flex flex-wrap gap-2">
              {actions.map((action, i) => Object.hasOwn(ACTION, action) && (
                <Button key={action} className="grow" variant={i === 0 ? "primary" : "tinted"} loading={pending === action}
                  disabled={busy} onClick={() => onDecide(action)}>
                  {ACTION[action].label}
                </Button>
              ))}
            </div>
            {item.allowed_actions.includes("create_followup") && (
              <p className="mt-2 break-keep text-footnote text-ink2">확인만 하면 후속 요청은 만들 수 없어요</p>
            )}
            {item.allowed_actions.includes("recheck") && (
              <p className="mt-2 break-keep text-footnote text-ink2">재점검을 누르면 이 업무가 다시 처리 대기 상태로 돌아가요.</p>
            )}
          </>
        ) : <p className="text-footnote text-ink2">다른 담당자 확인을 기다리고 있어요. 다시 불러오기를 누르면 최신 상태를 볼 수 있어요.</p>}
      </div>
    </article>
  );
}

export function ReviewsPage({ role }: { role: StaffRole }) {
  const { list, decide } = useStaffReviews();
  const qc = useQueryClient();
  const { state } = useLocation();
  const toast = useToast();
  const navigate = useNavigate();
  const [selected, setSelected] = useState<string | undefined>(state?.reviewId);
  useEffect(() => {
    if (state?.reviewId) void navigate(".", { replace: true, state: null });
  }, [navigate, state]);
  const panel = useRef<HTMLDivElement>(null);
  const rows = list.data ?? [];
  const actionable = rows.filter((r) => r.allowed_actions.length);
  /* 12/24 QA: "전체 27건"만으로는 무엇이 쌓였는지 알 수 없어 업무별로 나눠 보인다 */
  const kinds = [...rows.reduce((m, r) => { const k = WORK[r.target.work_type] ?? "그 밖의 업무"; return m.set(k, (m.get(k) ?? 0) + 1); }, new Map<string, number>())].sort((a, b) => b[1] - a[1]);
  const first = actionable[0] ?? rows[0];
  const item = selected ? rows.find((r) => r.id === selected) : first;
  // 일반 진입 때도 첫 상세를 고정한다. 새로 읽을 때 다른 상담으로 바뀌면 안 된다.
  useEffect(() => {
    if (!selected && first) setSelected(first.id);
  }, [selected, first]);
  const gone = selected && !item && list.isSuccess;
  const confirmed = list.isSuccess && decide.isSuccess ? decide.variables.consultCard : undefined;
  const nextCard = confirmed && !rows.some((r) => r.target.card_id === confirmed) ? confirmed : undefined;
  const consultations = useReviewConsultations(!!nextCard || rows.some((r) => !!consultCard(role, r)), list.dataUpdatedAt);
  const cards = consultations.isSuccess ? consultations.data : undefined;
  const choices = nextCard ? cards?.get(nextCard)?.choices : null;
  const busy = list.isFetching || decide.isPending;
  const conflict = decide.error instanceof ApiError && decide.error.status === 409;

  function choose(id: string) {
    setSelected(id);
    panel.current?.focus({ preventScroll: true });
    panel.current?.scrollIntoView({ block: "start" });
  }

  function submit(action: ReviewAction) {
    if (busy || !item || !item.allowed_actions.includes(action)) return;
    setSelected(item.id);
    const card = action === "confirm" ? consultCard(role, item) : undefined;
    decide.mutate({ id: item.id, version: item.version, action, consultCard: card }, {
      onSuccess: () => {
        toast({ kind: "ok", title: ACTION[action].done });
        choose(item.id);
      },
      onError: () => choose(item.id),
    });
  }

  return (
    <div className="mx-auto max-w-5xl px-4 pb-14 lg:px-8">
      <ScreenTop title="검토함" sub={list.isSuccess && `내가 확인할 항목 ${actionable.length}건, 다른 담당자를 기다리는 항목 ${rows.length - actionable.length}건`}
        right={<Button variant="plain" icon="retry" disabled={busy} onClick={() => {
          decide.reset();
          void list.refetch();
          if (role === "teacher") void qc.invalidateQueries({ queryKey: ["notes"] });
        }}>다시 불러오기</Button>}
      />
      {role === "teacher" && <MissingNotes />}
      <div ref={panel} tabIndex={-1} aria-busy={busy} className="mt-5 scroll-mt-5 outline-none">
        {nextCard && (
          <div className="mb-4 rounded-2xl bg-card p-5 shadow-card">
            <p className="text-body font-semibold">상담 검토를 마쳤어요.{" "}
              {choices != null &&
                (choices ? "예약은 받은함에서 확정해 주세요." : "학부모가 시간을 고르면 확정할 수 있어요")}</p>
            <Link to={inbox("teacher", nextCard, true)} state={{ reviewCard: nextCard, confirmed: true }}
              className="mt-2 inline-flex min-h-11 items-center gap-1 text-callout font-semibold text-accent-ink">
              상담 시간 확인하기<Icon name="chevR" />
            </Link>
          </div>
        )}
        {decide.isError && (
          <div role="alert" className="mb-4 rounded-lg bg-sun-tint px-4 py-3 text-callout">
            <b>{conflict ? "다른 곳에서 바뀌었어요" : errorText(decide.error).title}</b>
            {!gone && <p className="mt-1 text-footnote">최신 목록에서 내용을 다시 확인해 주세요.</p>}
          </div>
        )}
        {list.isError ? (
          <ErrorState error={list.error} retrying={list.isFetching} onRetry={() => void list.refetch()} />
        ) : list.isPending || (consultations.isLoading && !gone) ? (
          <SkeletonRows n={3} />
        ) : !rows.length && !gone ? (
          <StateView kind="empty" audience="staff" title="지금 검토할 항목이 없어요" />
        ) : (
          <div className="grid items-start gap-6 lg:grid-cols-[2fr_3fr]">
            {item ? <ReviewDetail key={item.id} role={role} item={item} heading={title(item, cards)} busy={busy} onDecide={submit}
              pending={decide.isPending && decide.variables.id === item.id ? decide.variables.action : undefined} /> : (
              <div role="status" className="rounded-2xl bg-card p-5 shadow-card lg:col-start-2">
                <p className="font-semibold">이미 처리돼서 목록에서 빠졌어요</p>
                {rows.length > 0 && <p className="text-callout text-ink2">목록에서 다음 항목을 골라 주세요.</p>}
              </div>
            )}
            {consultations.isLoading && rows.length > 0 ? <SkeletonRows n={3} /> : rows.length > 0 && <section aria-label="검토 목록" className="min-w-0 lg:col-start-1 lg:row-start-1">
              <h2 className="px-1 text-headline font-bold">검토 목록</h2>
              <p className="mb-2 mt-0.5 break-keep px-1 text-footnote text-ink2">{kinds.map(([k, n]) => `${k} ${n}건`).join(", ")}</p>
              <ul className="overflow-hidden rounded-2xl bg-card shadow-card">
                {rows.map((row) => (
                  <li key={row.id} className="[&+&]:border-t [&+&]:border-sep">
                    <button type="button" aria-current={row.id === item?.id ? "true" : undefined} disabled={busy}
                      onClick={() => { decide.reset(); choose(row.id); }}
                      className="flex w-full items-center gap-3 py-3 pr-11 pl-4 text-left hover:bg-fill aria-[current=true]:bg-tint lg:pr-4">
                      <span className="min-w-0 flex-1">
                        <b className="block text-callout [overflow-wrap:anywhere]">{title(row, cards)}</b>
                        <span className="mt-1 block truncate text-footnote text-ink2">{reasonText(row)}</span>
                      </span>
                      {row.allowed_actions.length ? <Icon name="chevR" className="size-4 text-accent-ink" /> : <Pill>읽기 전용</Pill>}
                    </button>
                  </li>
                ))}
              </ul>
            </section>}
          </div>
        )}
      </div>
    </div>
  );
}
