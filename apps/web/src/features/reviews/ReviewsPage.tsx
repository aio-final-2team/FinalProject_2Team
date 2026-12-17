import { useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { ApiError } from "@/api/client";
import { TYPE_LABEL } from "@/api/requests";
import { useStaffReviews, type ReviewAction, type StaffReview } from "@/api/reviews";
import { Button } from "@/components/Button";
import { Icon } from "@/components/Icon";
import { ErrorState, errorText } from "@/components/QueryState";
import { ScreenTop } from "@/components/ScreenTop";
import { SkeletonRows, StateView } from "@/components/StateView";
import { Pill } from "@/components/Tags";
import { useToast } from "@/components/Toast";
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
const ACTION: Record<ReviewAction, { label: string; done: string }> = {
  confirm: { label: "검토 확인", done: "검토를 확인했어요" },
  recheck: { label: "재점검", done: "다시 점검하도록 요청했어요" },
  create_followup: { label: "연결 요청 만들기", done: "연결 요청을 만들었어요" },
};
const title = (r: StaffReview) => `${WORK[r.target.work_type] ?? "업무"} · ${KIND[r.kind] ?? "검토"}`;
const consultCard = (role: StaffRole, item: StaffReview) =>
  role === "teacher" && item.kind === "consult_slots" ? item.target.card_id ?? undefined : undefined;

// 발송·공개·예약·기록 확정은 각 업무 화면에서만 한다. 요청 ID와 받은함 카드 ID는 다르다.
function original(role: StaffRole, target: StaffReview["target"]) {
  const { work_type: work, daily_note_id: note, card_id: card } = target;
  if (role === "teacher" && (note || work === "daily_note")) {
    return { to: note ? `/teacher/notes/${note}` : "/teacher/notes", label: "알림장" };
  }
  if (card) return { to: `/${role}/inbox/${card}`, label: "받은함에서 보기" };
  if (work === "pickup" || work === "medication") return { to: `/${role}/care`, label: "귀가·투약" };
  if (work === "photo") {
    return role === "teacher" && SHOW_OPTIONAL_FEATURES
      ? { to: "/teacher/photos", label: "활동 사진" }
      : { to: `/${role}/class-consents`, label: "보호자 동의 현황" };
  }
  if (work === "event_check" && role === "teacher") return { to: "/teacher/calendar", label: "원 일정" };
  if (target.source_kind === "request") return { to: `/${role}/inbox`, label: "받은함" };
  // shortcut: 상담 기록 상세 화면이 생기면 consultation_note_id로 연결한다.
}

function ReviewDetail({ role, item, busy, pending, onDecide }: {
  role: StaffRole;
  item: StaffReview;
  busy: boolean;
  pending?: ReviewAction;
  onDecide: (action: ReviewAction) => void;
}) {
  const link = original(role, item.target);
  const card = consultCard(role, item);
  return (
    <article aria-labelledby="review-title" className="min-w-0 rounded-2xl bg-card p-5 shadow-card lg:sticky lg:top-6 lg:col-start-2 lg:p-6">
      <Pill tone={item.allowed_actions.length ? "action" : "wait"}>{item.allowed_actions.length ? "내가 검토할 항목" : "읽기 전용"}</Pill>
      <h2 id="review-title" className="mt-3 text-title2 font-bold">{title(item)}</h2>
      {card && <p className="mt-3 break-keep text-body">받은함에서 보호자의 상담 요청과 선택한 시간을 확인해 주세요.</p>}
      <p className="mt-3 whitespace-pre-wrap text-callout leading-relaxed text-ink2 [overflow-wrap:anywhere]">{item.reason}</p>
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
              {item.allowed_actions.includes("create_followup") && "추가 업무를 따로 접수하려면 ‘연결 요청 만들기’를 선택해 주세요. "}
              {card ? "검토를 마친 뒤 받은함에서 예약을 따로 확정해 주세요." : "검토만으로는 발송이나 확정이 되지 않아요."}
            </p>
            <div className="flex flex-wrap gap-2">
              {item.allowed_actions.map((action, i) => Object.hasOwn(ACTION, action) && (
                <Button key={action} className="grow" variant={i === 0 ? "primary" : "tinted"} loading={pending === action}
                  disabled={busy} onClick={() => onDecide(action)}>
                  {ACTION[action].label}
                </Button>
              ))}
            </div>
          </>
        ) : <p className="text-footnote text-ink2">다시 불러오기를 누르면 최신 상태를 확인할 수 있어요.</p>}
      </div>
    </article>
  );
}

export function ReviewsPage({ role }: { role: StaffRole }) {
  const { list, decide } = useStaffReviews();
  const { state } = useLocation();
  const toast = useToast();
  const [selected, setSelected] = useState<string>();
  const panel = useRef<HTMLDivElement>(null);
  const rows = list.data ?? [];
  const actionable = rows.filter((r) => r.allowed_actions.length);
  const item = rows.find((r) => r.id === selected)
    ?? rows.find((r) => r.id === state?.reviewId)
    ?? actionable.find((r) => r.id !== decide.data?.id) ?? actionable[0] ?? rows[0];
  const confirmed = list.isSuccess && decide.isSuccess ? decide.variables.consultCard : undefined;
  const nextCard = confirmed && !rows.some((r) => r.target.card_id === confirmed) ? confirmed : undefined;
  const busy = list.isFetching || decide.isPending;
  const conflict = decide.error instanceof ApiError && decide.error.status === 409;

  function choose(id?: string) {
    setSelected(id);
    panel.current?.focus({ preventScroll: true });
    panel.current?.scrollIntoView({ block: "start" });
  }

  function submit(action: ReviewAction) {
    if (busy || !item.allowed_actions.includes(action)) return;
    setSelected(item.id);
    const card = action === "confirm" ? consultCard(role, item) : undefined;
    decide.mutate({ id: item.id, version: item.version, action, consultCard: card }, {
      onSuccess: () => {
        toast({ kind: "ok", title: ACTION[action].done });
        choose();
      },
      onError: () => choose(item.id),
    });
  }

  return (
    <div className="mx-auto max-w-5xl px-4 pb-14 lg:px-8">
      <ScreenTop title="검토함" sub={list.isSuccess && `내가 처리할 항목 ${actionable.length}건 · 전체 ${rows.length}건`}
        right={<Button variant="plain" icon="retry" disabled={busy} onClick={() => { decide.reset(); void list.refetch(); }}>다시 불러오기</Button>}
      />
      <div ref={panel} tabIndex={-1} aria-busy={busy} className="mt-5 scroll-mt-5 outline-none">
        {nextCard && (
          <div className="mb-4 rounded-2xl bg-card p-5 shadow-card">
            <p className="text-body font-semibold">상담 검토를 마쳤어요. 예약은 받은함에서 확정해 주세요.</p>
            <Link to={`/teacher/inbox/${nextCard}`} state={{ reviewCard: nextCard }}
              className="mt-2 inline-flex min-h-11 items-center gap-1 text-callout font-semibold text-accent-ink">
              상담 시간 확인하기<Icon name="chevR" />
            </Link>
          </div>
        )}
        {decide.isError && (
          <div role="alert" className="mb-4 rounded-lg bg-sun-tint px-4 py-3 text-callout">
            <b>{conflict ? "다른 곳에서 바뀌었어요" : errorText(decide.error).title}</b>
            <p className="mt-1 text-footnote">최신 목록에서 내용을 다시 확인해 주세요.</p>
          </div>
        )}
        {list.isError ? (
          <ErrorState error={list.error} retrying={list.isFetching} onRetry={() => void list.refetch()} />
        ) : list.isPending ? (
          <SkeletonRows n={3} />
        ) : !item ? (
          <StateView kind="empty" audience="staff" title="지금 검토할 항목이 없어요" />
        ) : (
          <div className="grid items-start gap-6 lg:grid-cols-[2fr_3fr]">
            <ReviewDetail role={role} item={item} busy={busy} onDecide={submit}
              pending={decide.isPending && decide.variables.id === item.id ? decide.variables.action : undefined} />
            <section aria-label="검토 목록" className="min-w-0 lg:col-start-1 lg:row-start-1">
              <h2 className="mb-2 px-1 text-headline font-bold">검토 목록</h2>
              <ul className="overflow-hidden rounded-2xl bg-card shadow-card">
                {rows.map((row) => (
                  <li key={row.id} className="[&+&]:border-t [&+&]:border-sep">
                    <button type="button" aria-current={row.id === item.id ? "true" : undefined} disabled={busy}
                      onClick={() => { decide.reset(); choose(row.id); }}
                      className="flex w-full items-center gap-3 py-3 pr-11 pl-4 text-left hover:bg-fill aria-[current=true]:bg-tint lg:pr-4">
                      <span className="min-w-0 flex-1">
                        <b className="block text-callout">{title(row)}</b>
                        <span className="mt-1 block truncate text-footnote text-ink2">{row.reason}</span>
                      </span>
                      {row.allowed_actions.length ? <Icon name="chevR" className="size-4 text-accent-ink" /> : <Pill>읽기 전용</Pill>}
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          </div>
        )}
      </div>
    </div>
  );
}
