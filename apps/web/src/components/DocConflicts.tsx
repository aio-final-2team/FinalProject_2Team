import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { useDocument, type Doc, type DocConflict } from "@/api/documents";
import { quoteText } from "@/domain/notes";

const CHOICES = [["new", "새 자료가 맞아요"], ["old", "원래 자료가 맞아요"], ["both", "다른 행사라 둘 다 맞아요"]] as const;
const CHOSEN = { new: "새 자료가 맞다고 정했어요", old: "원래 자료가 맞다고 정했어요", both: "서로 다른 행사라 둘 다 맞다고 정했어요" };
const box = { padding: 16, gap: 12 };

function Quote({ quote, value }: { quote: string; value: string }) {
  const at = quote.indexOf(value);
  return at < 0 ? <>{quote}</> : <>{quote.slice(0, at)}<b>{value}</b>{quote.slice(at + value.length)}</>;
}

function Question({ doc, c }: { doc: Doc; c: DocConflict }) {
  const qc = useQueryClient();
  const refresh = (...keys: string[][]) => keys.forEach((queryKey) => void qc.invalidateQueries({ queryKey }));
  const save = useMutation({
    mutationFn: (choice: string) => api<{ document: Doc }>(`/api/v1/documents/${doc.id}/conflicts/${c.id}`, { method: "POST", body: JSON.stringify({ choice }) }),
    onSuccess: ({ document }) => {
      qc.setQueryData(["document", doc.id], { ...doc, ...document });
      refresh(["overview"], ["documents"], ...(c.other_document_id ? [["document", c.other_document_id]] : []));
    },
    onError: (e) => { if (e instanceof ApiError && e.status === 409) refresh(["document", doc.id], ["overview"]); },
  });
  return (
    <section className="grid rounded-lg bg-card text-callout text-ink" style={box} aria-label={`${c.label} 맞는 쪽 고르기`}>
      <b className="text-headline">{c.label} · 자료마다 다르게 적혀 있어요</b>
      {(["new", "old"] as const).map((side) => (
        <div key={side} className="grid gap-2 rounded-md border border-line" style={{ padding: 12 }}>
          {c.lines?.filter((line) => line.side === side).map((line, i) => (
            <p key={i} className="break-words">
              <span className="block text-footnote text-ink2">{side === "new" ? "새 자료" : "원래 자료"} · {line.document_title}</span>
              <Quote quote={quoteText(line.quote)} value={quoteText(line.value)} />
            </p>
          ))}
        </div>
      ))}
      {c.can_choose ? (
        <div className="grid gap-2">
          {CHOICES.map(([choice, label]) => (
            <button key={choice} type="button" style={{ minHeight: 44 }} className="rounded-md bg-tint p-2 font-semibold text-accent-ink" disabled={save.isPending} onClick={() => save.mutate(choice)}>{label}</button>
          ))}
        </div>
      ) : <p className="text-footnote text-ink2">원장님이 골라요.</p>}
      {save.isError && <p role="alert" className="text-footnote text-danger">{save.error instanceof ApiError && save.error.status === 409 ? "그 사이 자료가 바뀌었거나 다른 분이 먼저 골랐어요." : "저장하지 못했어요. 다시 눌러 주세요."}</p>}
    </section>
  );
}

function Retry({ doc }: { doc: Doc }) {
  const qc = useQueryClient();
  const again = useMutation({
    mutationFn: () => api<{ document: Doc }>(`/api/v1/documents/${doc.id}/comparison`, { method: "POST" }),
    onSuccess: ({ document }) => { qc.setQueryData(["document", doc.id], { ...doc, ...document }); void qc.invalidateQueries({ queryKey: ["overview"] }); },
    onError: () => void qc.invalidateQueries({ queryKey: ["document", doc.id] }),
  });
  return (
    <section className="grid rounded-lg bg-card text-callout text-ink" style={box} aria-label="다른 자료와 맞춰 보기">
      <b className="text-headline">{doc.event_review?.state === "failed" ? "자료에 적힌 일정을 읽지 못했어요" : "다른 자료와 못 맞춰 본 곳이 있어요"}</b>
      <p className="text-footnote text-ink2">거기에 날짜나 시간이 다르게 적혀 있어도 아직 알려 드리지 못해요.</p>
      <button type="button" style={{ minHeight: 44 }} className="rounded-md bg-tint p-2 font-semibold text-accent-ink" disabled={again.isPending} onClick={() => again.mutate()}>다시 맞춰 보기</button>
    </section>
  );
}

/** 다른 자료와 다르게 적힌 곳(4-1). 자료는 바로 쓰이고, 걸린 줄만 사람이 맞는 쪽을 고른다 */
export function DocConflicts({ id }: { id: string }) {
  const doc = useDocument(id).data;
  if (!doc) return null;
  const all = doc.conflicts ?? [];
  return (
    <>
      {doc.comparison === "waiting" && <p role="status" className="text-footnote text-ink2">다른 자료와 맞춰 보는 중이에요. 창을 닫아도 자료에서 다시 볼 수 있어요.</p>}
      {doc.comparison === "failed" && <Retry doc={doc} />}
      {all.filter((c) => c.id && !c.choice).map((c) => <Question key={c.id} doc={doc} c={c} />)}
      {all.map((c) => c.choice && <p key={c.id} className="text-footnote text-ink2">{c.label} · {CHOSEN[c.choice]}</p>)}
    </>
  );
}
