import { ClosedDayChange } from "./ClosedDayChange";
import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { useDocument, type Doc, type EventRow } from "@/api/documents";
import type { EventIn } from "@/api/staff";
import { useSession } from "@/app/session";
import { canSetClosedDay } from "@/domain/calendar";
import { dateLabel, quoteText } from "@/domain/notes";

const KIND = { event: "모이는 날", period: "기간", closed: "쉬는 날" };
const kindOf = (r: EventRow): keyof typeof KIND => (r.closed ? "closed" : r.kind);
const span = (first: string, last?: string | null) => (last && last !== first ? `${dateLabel(first)}~${dateLabel(last)}` : dateLabel(first));
const when = (r: EventRow) => (r.weekdays.length ? `${span(r.date, r.last_date)} 매주 ${r.weekdays.join("·")}` : span(r.date, r.end_date));
/** 확인하면 이 줄이 원 일정이 된다. 앞 판에서 확인한 날이 있으면 그 일정을 옮긴다 */
const asIs = (doc: Doc, r: EventRow): EventIn => ({ document_id: doc.id, title: r.title, date: r.date, end_date: r.end_date, closed: r.closed, kind: r.kind,
  replaces: r.before ?? { event_id: r.id, date: r.date, end_date: r.end_date, closed: r.closed } });
const button = "rounded-md bg-tint p-2 text-footnote font-semibold text-accent-ink";
const field = "min-w-0 rounded-md border border-sep bg-card p-2 text-callout";
type Save = { add: EventIn[] } | { remove: string };

function Edit({ doc, r, closes, busy, save, onClose }: { doc: Doc; r: EventRow; closes: boolean; busy: boolean; save: (v: Save) => void; onClose: () => void }) {
  const [v, setV] = useState({ title: r.title, date: r.date, end: r.end_date ?? "", kind: kindOf(r) });
  const put = (more: Partial<typeof v>) => setV({ ...v, ...more });
  return (
    <form className="grid gap-2" onSubmit={(e) => { e.preventDefault(); save({ add: [{ ...asIs(doc, r), title: v.title.trim(), date: v.date, end_date: v.end || null, closed: v.kind === "closed", kind: v.kind === "event" ? "event" : "period" }] }); }}>
      <input className={field} aria-label="일정 이름" required maxLength={100} value={v.title} onChange={(e) => put({ title: e.target.value })} />
      <div className="flex gap-2">
        <input className={`${field} flex-1`} aria-label="날짜" type="date" required value={v.date} onChange={(e) => put({ date: e.target.value })} />
        <input className={`${field} flex-1`} aria-label="끝나는 날" type="date" min={v.date} value={v.end} onChange={(e) => put({ end: e.target.value })} />
      </div>
      <select className={field} aria-label="종류" value={v.kind} onChange={(e) => put({ kind: e.target.value as keyof typeof KIND })}>
        {(Object.keys(KIND) as (keyof typeof KIND)[]).filter((k) => closes || k !== "closed").map((k) => <option key={k} value={k}>{KIND[k]}</option>)}
      </select>
      <div className="flex gap-2">
        <button type="submit" style={{ minHeight: 44 }} className={`${button} flex-1`} disabled={busy}>이대로 확인</button>
        <button type="button" style={{ minHeight: 44 }} className="p-2 text-footnote text-ink2" onClick={onClose}>닫기</button>
      </div>
    </form>
  );
}

function Line({ doc, r, closes, busy, save }: { doc: Doc; r: EventRow; closes: boolean; busy: boolean; save: (v: Save) => void }) {
  const [edit, setEdit] = useState(false);
  const [yes, no] = r.missing ? ["그대로 둬요", "지워요"] : ["맞아요", "일정이 아니에요"];
  const shut = r.closed || r.before?.closed;
  /* 확인했던 일정을 내리거나 원 전체 일정의 날을 바꾸는 일은 원장님 몫이다. 아직 확인 전인 줄은 담임도 확인하고 뺀다(서버와 같다) */
  const whole = !doc.classroom_ids?.length;
  const mine = closes || !(shut || (r.before && whole));
  return (
    <li className="grid gap-2 rounded-md bg-fill" style={{ padding: 12 }}>
      <p>
        <b>{r.title}</b> <span className="text-footnote text-ink2">{KIND[kindOf(r)]}</span>
        <span className="block">{r.before ? `${span(r.before.date, r.before.end_date)} → ${when(r)}로 바뀌었어요` : r.status === "unread" ? `${when(r)}이 맞나요?` : when(r)}</span>
      </p>
      {r.missing ? <p className="text-footnote text-ink2">앞 자료에는 있었는데 새 자료에는 없어요.</p>
        : r.quote && <p className="break-words text-footnote text-ink2">원문 · {quoteText(r.quote)}</p>}
      {r.status === "unread" && r.reason && <p className="text-footnote text-danger">{r.reason}</p>}
      {r.conflict ? <p className="text-footnote text-ink2">다른 자료와 달라요. 위에서 맞는 쪽을 골라 주세요.</p>
        : r.status === "confirmed" && !r.missing ? <p className="text-footnote text-ink2">확인했어요</p>
        : !mine ? <p className="text-footnote text-ink2">{shut ? "쉬는 날은 원장님이 정해요." : "전에 확인한 원 전체 일정이 바뀌었어요. 원장님이 정해요."}</p>
        : edit ? <Edit doc={doc} r={r} closes={closes && !doc.classroom_ids?.length} busy={busy} save={save} onClose={() => setEdit(false)} /> : (
          <div className="flex flex-wrap gap-2">
            <button type="button" style={{ minHeight: 44 }} className={`${button} flex-1`} disabled={busy} onClick={() => save({ add: [asIs(doc, r)] })}>{r.closed && !r.missing ? "쉬는 날로 정하기" : yes}</button>
            {(closes || !r.missing || !whole) && <button type="button" style={{ minHeight: 44, paddingInline: 12 }} className={`${button} shrink-0 whitespace-nowrap`} disabled={busy} onClick={() => setEdit(true)}>고치기</button>}
            {(closes || !r.missing) && <button type="button" style={{ minHeight: 44 }} className="p-2 text-footnote text-ink2" disabled={busy} onClick={() => save({ remove: r.id })}>{no}</button>}
          </div>
        )}
    </li>
  );
}

/** AI가 이 자료에서 옮긴 일정(4-2). 원문 줄과 견줘 확인한 것만 보호자의 원 일정에 보인다 */
export function EventReview({ id }: { id: string }) {
  const doc = useDocument(id).data;
  const closes = canSetClosedDay(useSession().role);
  const qc = useQueryClient();
  const save = useMutation({
    mutationFn: async (v: Save) => {
      if ("remove" in v) await api(`/api/v1/calendar/events/${v.remove}`, { method: "DELETE" });
      else for (const event of v.add) await api("/api/v1/calendar/events", { method: "POST", body: JSON.stringify(event) });
    },
    onSettled: () => { for (const key of [["document", id], ["calendar"], ["overview"], ["documents"]]) void qc.invalidateQueries({ queryKey: key }); },
  });
  const [impact, setImpact] = useState<Save | null>(null);
  const submit = (v: Save) => "add" in v && v.add.some((e) => e.closed || e.replaces?.closed) ? setImpact(v) : save.mutate(v);
  const review = doc?.event_review;
  if (!doc || !review) return null;
  if (review.state === "reading") return <p role="status">자료에 적힌 일정을 옮기는 중이에요. 창을 닫아도 자료에서 다시 볼 수 있어요.</p>;
  if (!review.rows.length && !review.unread_pages?.length && !review.partial_pages?.length) return null; /* 못 읽었을 때는 '다시 맞춰 보기'가 같이 다시 읽는다 */
  /* 쉬는 날은 보호자·버스·상담까지 바꾸니 한꺼번에 확인하지 않고 원장님이 원문을 보고 하나씩 정한다 */
  const ready = review.rows.filter((r) => r.status === "pending" && !r.conflict && !r.closed && !r.before?.closed && (closes || !r.before || !!doc.classroom_ids?.length));
  return (
    <section className="grid rounded-lg bg-card text-callout text-ink" style={{ padding: 16, gap: 12 }} aria-label="자료에 적힌 일정">
      <b className="text-headline">자료에 적힌 일정 {review.rows.length}개</b>
      <p className="text-footnote text-ink2">확인한 일정만 보호자의 원 일정에 보여요.</p>
      {review.unread_pages?.map((page) => <p key={page} role="status" className="text-footnote text-danger">{page}쪽은 못 읽었어요. 원문을 보고 확인해 주세요.</p>)}
      {review.partial_pages?.map((page) => <p key={page} role="status" className="text-footnote text-danger">{page}쪽은 그림 일부를 못 읽었어요. 원문을 보고 확인해 주세요.</p>)}
      <ul className="grid gap-2">{review.rows.map((r) => <Line key={r.id} doc={doc} r={r} closes={closes} busy={save.isPending} save={submit} />)}</ul>
      {ready.length > 1 && <button type="button" style={{ minHeight: 44 }} className="rounded-md bg-ink p-3 text-card" disabled={save.isPending} onClick={() => save.mutate({ add: ready.map((r) => asIs(doc, r)) })}>{save.isPending ? "저장 중" : `${review.rows.some((r) => r.closed && r.status === "pending") ? "쉬는 날 말고 " : "확인 전 "}${ready.length}개 모두 맞아요`}</button>}
      {impact && "add" in impact && <ClosedDayChange closed={impact.add[0].closed} busy={save.isPending} onCancel={() => setImpact(null)} onConfirm={() => save.mutate(impact, { onSuccess: () => setImpact(null) })} />}
      {save.isError && <p role="alert" className="text-footnote text-danger">{(save.error instanceof ApiError && save.error.status !== 409 && save.error.message) || "그 사이 일정이 바뀌었어요. 다시 보고 눌러 주세요."}</p>}
    </section>
  );
}
