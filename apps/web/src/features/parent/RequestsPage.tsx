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

/** 요청 탭에 모으는 종류. 투약·귀가는 홈의 오늘 하원·투약 칸에서 본다(12/03 성주 3.B) */
const KINDS = [["inquiry", "문의", "inquiry"], ["consultation", "상담", "consult"], ["complaint", "민원", "complaint"]] as const;
const ICON: Record<string, string> = Object.fromEntries(KINDS.map(([t, , i]) => [t, i]));
const DONE_OPEN = "yuchion.parent.requests.doneOpen";
const readOpen = () => { try { return localStorage.getItem(DONE_OPEN) === "1"; } catch { return false; } };

/**
 * P-02 요청 탭: 가이드 + 지금 어디까지 왔는지(12/03 시안 X).
 * 유치온 친구 안내 → 이렇게 진행돼요(3단계) → 진행 중 → 끝난 요청(접기). 실제 대화·보내기는 유치온 친구에서 한다.
 */
export function RequestsPage() {
  const q = useMyRequests();
  const items = (q.data?.items ?? []).filter((r) => r.type in ICON);
  const open = items.filter((r) => !isClosed(r.status));
  const done = items.filter((r) => isClosed(r.status));
  const [doneOpen, setDoneOpen] = useState(readOpen);
  const toggle = () => setDoneOpen((v) => { try { localStorage.setItem(DONE_OPEN, v ? "0" : "1"); } catch { /* 저장 안 돼도 화면은 그대로 */ } return !v; });

  return (
    <div className="mx-auto max-w-[680px] px-4 pb-8">
      <ScreenTop audience="parent" title="요청" sub={q.data ? `진행 중 ${open.length} · 끝난 요청 ${done.length}` : " "} />
      <div className="mb-4" />

      <section aria-label="유치온 친구 안내" className="flex items-center gap-3 rounded-2xl bg-card p-4 shadow-card">
        <Buddy face="guide" className="size-14 shrink-0" />
        <div className="min-w-0">
          <b className="block font-display text-headline">유치온 친구에게 말하면 돼요</b>
          <p className="mt-0.5 text-footnote text-ink2">종류를 고르거나 그냥 말해도 선생님께 전해 드려요.</p>
          <div className="mt-2.5 flex flex-wrap gap-1.5">
            {KINDS.map(([t, label]) => (
              <Link key={t} to={`/parent/requests/new?type=${t}`} className="inline-flex h-9 items-center rounded-md bg-fill px-3 text-footnote font-bold text-ink active:scale-[.97]">{label}</Link>
            ))}
          </div>
        </div>
      </section>

      <section aria-label="이렇게 진행돼요" className="mt-3 rounded-2xl bg-card px-4 pb-1 pt-3.5 shadow-card">
        <h2 className="font-display text-callout font-bold">이렇게 진행돼요</h2>
        <ol>
          {[["유치온 친구에게 말해요", "문의·상담·민원 모두 대화로 보내요"], ["선생님이 확인해요", "선생님이 보고 답을 준비해요"], ["답을 받아요", "민원은 답을 보고 ‘확인했어요’를 눌러 주세요"]].map(([t, s], i) => (
            <li key={t} className="flex items-start gap-3 border-t border-sep py-2.5 first:border-0">
              <span aria-hidden className="grid size-7 shrink-0 place-items-center rounded-md bg-fill font-display text-footnote font-bold">{i + 1}</span>
              <span className="min-w-0"><b className="block text-callout">{t}</b><span className="block text-footnote text-ink2">{s}</span></span>
            </li>
          ))}
        </ol>
      </section>

      <QueryState queries={[q]} skeleton={3} errorTitle="요청을 불러오지 못했어요">
        <div className="mb-2 mt-6 flex items-baseline justify-between px-1">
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
