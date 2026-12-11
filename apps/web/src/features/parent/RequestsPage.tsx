import { useState } from "react";
import { Link } from "react-router";
import { TYPE_LABEL, useMyRequests, type RequestSummary } from "@/api/requests";
import { Buddy } from "@/components/Brand";
import { Icon } from "@/components/Icon";
import { ScreenTop } from "@/components/ScreenTop";
import { QueryState } from "@/components/QueryState";
import { term } from "@/domain/wording";
import { fmtDate } from "@/domain/datetime";
import { isClosed, statusTone } from "./parts";

/** 문의·상담·민원은 요청 탭, 투약·귀가는 홈의 오늘 확인할 일에서 본다. */
const KINDS = [["inquiry", "문의", "inquiry"], ["consultation", "상담", "consult"], ["complaint", "민원", "complaint"]] as const;
const ICON: Record<string, string> = Object.fromEntries(KINDS.map(([t, , i]) => [t, i]));
const DONE_OPEN = "yuchion.parent.requests.doneOpen";
const readOpen = () => { try { return localStorage.getItem(DONE_OPEN) === "1"; } catch { return false; } };

/**
 * P-02 요청 탭: 진행 상황을 먼저 보여 주고, 새 요청은 유치온 친구로 연다.
 */
export function RequestsPage() {
  const q = useMyRequests();
  const items = (q.data?.items ?? []).filter((r) => r.type in ICON);
  const [filter, setFilter] = useState<string>("all");
  const visible = filter === "all" ? items : items.filter((r) => r.type === filter);
  const open = visible.filter((r) => !isClosed(r.status));
  const done = visible.filter((r) => isClosed(r.status));
  const [doneOpen, setDoneOpen] = useState(readOpen);
  const toggle = () => setDoneOpen((v) => { try { localStorage.setItem(DONE_OPEN, v ? "0" : "1"); } catch { /* 저장 안 돼도 화면은 그대로 */ } return !v; });

  return (
    <div className="mx-auto max-w-[680px] px-4 pb-8">
      <ScreenTop audience="parent" title="요청" sub="선생님께 전한 내용과 답변을 확인해요" />
      <Link to="/parent/requests/new" className="mt-4 flex min-h-16 items-center gap-3 rounded-2xl bg-tint px-4 py-3 active:scale-[.99]">
        <Buddy face="guide" className="size-11 shrink-0" />
        <span className="min-w-0 flex-1"><b className="block font-display text-callout">새로 이야기하기</b><span className="block text-footnote text-ink2">문의·상담·민원을 선생님께 전해요</span></span>
        <Icon name="chevR" className="size-4 shrink-0 text-accent-ink" />
      </Link>
      <div className="mt-4 flex gap-2 overflow-x-auto pb-1" role="group" aria-label="요청 종류">
        {[["all", "전체"], ...KINDS.map(([type, label]) => [type, label])].map(([type, label]) => <button key={type} type="button" aria-pressed={filter === type} onClick={() => setFilter(type)} className={`min-h-9 shrink-0 rounded-full px-3.5 text-footnote font-semibold ${filter === type ? "bg-brand-fill text-on-brand" : "bg-card text-ink2 shadow-card"}`}>{label}</button>)}
      </div>

      <QueryState queries={[q]} skeleton={3} errorTitle="요청을 불러오지 못했어요">
        <div className="mb-2 mt-5 flex items-baseline justify-between px-1">
          <h2 className="text-headline font-bold">진행 중</h2>
          <span className="text-caption font-semibold text-ink2">{open.length}</span>
        </div>
        {open.length ? <ul className="overflow-hidden rounded-2xl bg-card shadow-card">{open.map((r) => <Row key={r.id} r={r} />)}</ul> : (
          <p className="rounded-2xl bg-card px-4 py-5 text-center text-callout text-ink2 shadow-card">진행 중인 요청이 없어요.</p>
        )}

        {done.length > 0 && (
          <section aria-label="끝난 요청" className="mt-4 overflow-hidden rounded-2xl bg-card shadow-card">
            <button type="button" aria-expanded={doneOpen} onClick={toggle} className="flex min-h-12 w-full items-center justify-between px-4 text-callout font-bold text-ink2 active:bg-fill">
              끝난 요청 {done.length}
              <span className="flex items-center gap-1 text-footnote">{doneOpen ? "접기" : "펼치기"}<Icon name="chevR" className={`size-4 transition-transform ${doneOpen ? "-rotate-90" : "rotate-90"}`} /></span>
            </button>
            {doneOpen && <ul className="border-t border-sep">{done.map((r) => <Row key={r.id} r={r} />)}</ul>}
          </section>
        )}
      </QueryState>
    </div>
  );
}

/** 한 줄: 종류 아이콘 칸(색 없음, 7.3) · 상태 글자(7.2) · 제목. 진행 막대는 상세에서만 보여 준다(12/03) */
function Row({ r }: { r: RequestSummary }) {
  return (
    <li className="[&+&]:border-t [&+&]:border-sep">
      <Link to={`/parent/requests/${r.id}`} className="flex min-h-16 items-center gap-3 px-4 py-3 active:bg-fill">
        <span aria-label={TYPE_LABEL[r.type]} className="grid size-8 shrink-0 place-items-center rounded-md bg-fill text-ink"><Icon name={ICON[r.type] ?? "inquiry"} className="size-[18px]" /></span>
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline justify-between gap-2">
            <span className={`text-footnote font-bold ${statusTone(r.status, r.type)}`}>{term(r.status_label)}</span>
            <time className="shrink-0 text-caption tabular-nums text-ink2">{fmtDate(r.updated_at)}</time>
          </span>
          <b className="mt-0.5 block truncate text-callout">{r.title ?? "제목 없음"}</b>
        </span>
        <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
      </Link>
    </li>
  );
}
