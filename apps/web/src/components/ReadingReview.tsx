import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, fetchBlobUrl } from "@/api/client";
import { useDocument, type Doc, type ReadingLine } from "@/api/documents";
import { Sheet } from "@/components/Sheet";

export const readingLineInput = (value: string) => value.replace(/\r\n|[\n\r\u2028\u2029]/g, " ");

const button = "min-h-11 flex-1 rounded-md bg-tint p-3 text-footnote font-semibold text-accent-ink";
function Picture({ id, line }: { id: string; line: ReadingLine }) {
  const [url, setUrl] = useState<string>();
  const [failed, setFailed] = useState(false);
  const [large, setLarge] = useState(false);
  useEffect(() => {
    let active = true;
    let object: string | undefined;
    void fetchBlobUrl(`/api/v1/documents/${id}/reading/${line.id}/image`).then((value) => {
      object = value;
      if (active) setUrl(value); else URL.revokeObjectURL(value);
    }).catch(() => { if (active) setFailed(true); });
    return () => { active = false; if (object) URL.revokeObjectURL(object); };
  }, [id, line.id]);
  return <>
    {url ? <button type="button" className="min-h-11 w-full overflow-hidden rounded-md bg-fill" aria-label={`${line.page}쪽 그림 크게 보기`} onClick={() => setLarge(true)}>
      <img src={url} alt={`${line.page}쪽에서 이 줄이 적힌 ${line.has_box ? "곳" : "전체 그림"}`} className="w-full object-contain" style={{ maxHeight: line.has_box ? 220 : 150 }} />
      <span className="block text-caption text-ink2" style={{ padding: 8 }}>{line.page}쪽 · 누르면 크게 볼 수 있어요</span>
    </button> : <p role="status" className="text-footnote text-ink2">{failed ? "그림을 불러오지 못했어요. 원문을 봐 주세요." : "그림을 불러오는 중이에요."}</p>}
    <Sheet full open={large} onClose={() => setLarge(false)} title={`${line.page}쪽 원문`}>
      {url && <img src={url} alt={`${line.page}쪽 확인할 그림`} className="w-full" />}
    </Sheet>
  </>;
}

export function ReadingReview({ id }: { id: string }) {
  const review = useDocument(id).data?.reading_review;
  const qc = useQueryClient();
  const [editing, setEditing] = useState<string | null>(null);
  const [text, setText] = useState("");
  const save = useMutation({
    mutationFn: ({ line, text }: { line: string; text: string | null }) => api<{ reading_review: Doc["reading_review"] }>(`/api/v1/documents/${id}/reading/${line}`, { method: "POST", body: JSON.stringify({ text: text === null ? null : readingLineInput(text) }) }),
    onSuccess: (response) => {
      setEditing(null);
      qc.setQueryData<Doc>(["document", id], (old) => old && { ...old, reading_review: response.reading_review });
      for (const key of [["document", id], ["documents"], ["calendar"], ["overview"]]) void qc.invalidateQueries({ queryKey: key });
    },
  });
  if (!review || (!review.lines.length && !review.notes.length)) return null;
  return <section className="grid min-w-0 rounded-lg bg-card text-callout text-ink" style={{ padding: 16, gap: 12 }} aria-label="그림과 다를 수 있는 곳">
    {!!review.lines.length && <h2 className="text-headline font-semibold">그림과 다를 수 있는 곳 {review.lines.length}군데</h2>}
    <ul className="grid gap-3">{review.lines.map((line) => <li key={line.id} className="grid min-w-0 gap-3 rounded-md bg-fill" style={{ padding: 12 }}>
      <Picture id={id} line={line} />
      {editing === line.id ? <form className="grid gap-2" onSubmit={(event) => { event.preventDefault(); if (text.trim()) save.mutate({ line: line.id, text }); }}>
        <textarea autoFocus className="min-w-0 w-full rounded-md border border-sep bg-card text-ink" style={{ padding: 12 }} aria-label={`${line.page}쪽 고칠 글`} rows={2} maxLength={8000} value={text} onChange={(event) => setText(readingLineInput(event.target.value))} />
        <div className="flex gap-2"><button type="submit" className={button} disabled={save.isPending || !text.trim()}>{save.isPending ? "저장하는 중이에요" : "저장"}</button>
          <button type="button" className={button} disabled={save.isPending} onClick={() => setEditing(null)}>취소</button></div>
      </form> : <>
        <p className="whitespace-pre-wrap break-words">{line.text}</p>
        <div className="flex gap-2"><button type="button" className={button} disabled={save.isPending} onClick={() => save.mutate({ line: line.id, text: null })}>맞아요</button>
          <button type="button" className={button} disabled={save.isPending} onClick={() => { save.reset(); setText(line.text); setEditing(line.id); }}>고치기</button></div>
      </>}
    </li>)}</ul>
    {review.notes.map((note) => <p key={note} className="text-footnote text-ink2">{note}</p>)}
    {save.isError && <p role="alert" className="text-footnote text-danger">{save.error instanceof ApiError ? save.error.message : "저장하지 못했어요. 다시 눌러 주세요."}</p>}
  </section>;
}
