import { useState, type ReactNode } from "react";
import { usePreparation, type PreparationNote } from "@/api/reviews";
import { ApiError } from "@/api/client";
import { Chev } from "./Icons";
import { LoadFailLine } from "./OnState";
import { mdDow, mdText } from "./when";

/** 누르면 그 아래로 펼쳐지는 한 줄 */
function Fold({ title, note, children }: { title: string; note: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button type="button" className="li" aria-expanded={open} onClick={() => setOpen(!open)} style={{ width: "100%", textAlign: "left", gap: 10 }}>
        <span className="f1" style={{ minWidth: 0 }}><span className="t" style={{ display: "block", overflowWrap: "anywhere" }}>{title}</span><span className="m num" style={{ display: "block" }}>{note}</span></span>
        <span className="chev" style={{ display: "inline-flex", transform: open ? "rotate(90deg)" : undefined }}><Chev /></span>
      </button>
      {open && <div style={{ display: "grid", gap: 10, padding: "2px 0 14px" }}>{children}</div>}
    </div>
  );
}

const Day = ({ date, text }: PreparationNote) => (
  <div><p className="cap num">{mdDow(date)}</p><p className="fn" style={{ color: "var(--ink)", whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{text}</p></div>
);

/** 상담 준비의 지난 알림장(12/30). 달라진 것은 AI가 고르고, 담임이 누르면 근거가 된 날의 글을 그대로 보인다.
    AI가 답하지 못했으면(changes가 null) 지난 알림장만 보인다. 준비가 없는 상담(404)이면 아무것도 그리지 않는다 */
export function Preparation({ sourceId, card }: { sourceId: string; card?: boolean }) {
  const q = usePreparation(sourceId, false), found = usePreparation(sourceId, true);
  const wrap = (body: ReactNode) => (card ? <section className="card" aria-label="상담 준비">{body}</section> : body);
  if (q.isPending) return wrap(<p className="fn" role="status">지난 알림장을 불러오고 있어요.</p>);
  if (q.isError) return q.error instanceof ApiError && q.error.status === 404 ? null
    : wrap(<LoadFailLine text="지난 알림장을 불러오지 못했어요" onRetry={() => void q.refetch()} />);
  const { notes } = q.data, changes = q.data.changes ?? found.data?.changes;
  if (!notes?.length) return null; // 배포 중 옛 서버가 답하면 목록이 없다. 상담 화면은 그대로 열려야 한다
  const months = [...new Set(notes.map((n) => n.date.slice(0, 7)))].reverse();
  return wrap(
    <>
      {!changes && found.isPending && <p className="fn" role="status">AI가 지난 알림장을 읽고 달라진 것을 찾고 있어요.</p>}
      {changes?.length === 0 && <p className="fn">지난 알림장에서 뚜렷한 변화는 찾지 못했어요.</p>}
      {changes && changes.length > 0 && (
        <section aria-label="그동안 달라진 것">
          <p className="hl">그동안 달라진 것</p>
          <p className="cap">AI가 보낸 알림장에서 골랐어요. 누르면 그날 쓴 글이 나와요.</p>
          <div className="list">{changes.map((c) => (
            <Fold key={c.text} title={c.text} note={`${mdText(c.dates[0])} ~ ${mdText(c.dates[c.dates.length - 1])} · 알림장 ${c.dates.length}개`}>
              {notes.filter((n) => c.dates.includes(n.date)).map((n) => <Day key={n.date} {...n} />)}
            </Fold>
          ))}</div>
        </section>
      )}
      <section aria-label="지난 알림장">
        <p className="hl">지난 알림장</p>
        <div className="list">{months.map((month) => {
          const days = notes.filter((n) => n.date.startsWith(month)).reverse();
          return <Fold key={month} title={`${Number(month.slice(5))}월`} note={`알림장 ${days.length}개`}>{days.map((n) => <Day key={n.date} {...n} />)}</Fold>;
        })}</div>
      </section>
    </>,
  );
}
