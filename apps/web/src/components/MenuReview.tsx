import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { useDocument, type Doc, type MenuReview as Review, type MenuRow } from "@/api/documents";
import { AllergyQuestions } from "./AllergyQuestions";
import { fmtDate } from "@/domain/datetime";
import { AGENT } from "@/domain/agentNames";
import { quoteText } from "@/domain/notes";

const meals = ["아침", "오전 간식", "점심", "오후 간식", "저녁"];
const when = (r: { day?: string | null; meal?: string | null }) => [r.day && fmtDate(r.day), r.meal].filter(Boolean).join(" ");
const field = "min-w-0 rounded-md border border-sep bg-card p-2 text-callout";
type Pair = [string, string];
function editable(row?: MenuRow) {
  const here = row?.evidence.lines?.[0];
  return { id: row?.id, day: row?.day ?? "", meal: row?.meal || "점심", when: here?.when ?? "",
    label: here?.label ?? row?.meal ?? "", foods: row?.dishes.length ?
      row.dishes.map(d => [d.name, d.marks] as Pair) : [["", ""]] as Pair[] };
}

function Pairs({ values, labels, onChange }: {values: Pair[]; labels: Pair; onChange: (list:Pair[]) => void}) {
  return <>
    {values.map((pair, i) => (
      <div key={i} className="flex gap-1">
        {pair.map((v, j) => <input key={j} aria-label={labels[j]} placeholder={labels[j]} value={v}
          className={field + (j ? " w-24" : " flex-1")} maxLength={100}
          onChange={e => onChange(values.map((p, k) => k !== i ? p : j ? [p[0], e.target.value] : [e.target.value, p[1]]))} />)}
        <button type="button" aria-label={labels[0]+" 지우기"} onClick={() => onChange(values.filter((_, k) => k !== i))}>×</button>
      </div>
    ))}
    <button type="button" className="text-footnote font-semibold text-accent-ink" onClick={() => onChange([...values, ["", ""]])}>+ {labels[0]} 추가</button>
  </>;
}

function Editor({ doc, review }: {doc: Doc; review: Review}) {
  const qc = useQueryClient();
  const dated = review.rows.filter(r => r.day);
  const [rows, setRows] = useState(() => dated.map(editable));
  const [legend, setLegend] = useState<Pair[]>(() => Object.entries(review.rows.find(r => !r.day)?.legend ?? review.rows[0]?.legend ?? {}).map(([n,name]) => [n,name ?? ""] as Pair));
  const other = review.alternatives ?? [];
  const [noMenu, setNoMenu] = useState(false);
  const save = useMutation({
    mutationFn: () => api<{menu_review:Review}>(`/api/v1/documents/${doc.id}/menu`, {method:"PUT", body: JSON.stringify({
      rows, legend: legend.map(([n,name]) => [Number(n), name]), no_menu: noMenu,
      version: review.rows.map(r=>r.id), replace: other.map(r=>r.id),
    })}),
    onSuccess: data => {
      qc.setQueryData(["document",doc.id], {...doc,...data});
      for (const key of ["overview","meals"]) void qc.invalidateQueries({queryKey:[key]});
    },
  });
  const patch = (i:number, change:Partial<ReturnType<typeof editable>>) => setRows(rows.map((r, k) => i === k ? {...r,...change} : r));
  /* 못 읽었거나 다른 자료와 다를 때만 펼쳐 보인다. 그 밖에는 고칠 때만 열게 한 줄로 접는다(12/29 성주) */
  const trouble = !dated.length || !!other.length || review.rows.some(r => r.status === "unread");
  if (!trouble && !review.editable) return null;
  const body = (
    <>
      {review.rows.filter(r=>r.status==="unread").map(r =>
        <p role="alert" key={r.id}>못 읽음 · {when(r)} {r.evidence.reason} {r.evidence.unused?.map(t=>t.token).join(", ")}</p>)}
      {other.map(r => <p key={r.id}>다른 자료와 달라요 · {r.title} · {when(r)} · {r.dishes.map(d=>d.name+d.marks).join(", ")}</p>)}
      {rows.map((r,i) => {
        const original = dated.find(o => o.id === r.id);
        return (
          <details key={r.id ?? i} className="rounded-md border border-line p-2">
            <summary style={{padding: 10}}>{when(r)} · {r.foods.map(([name,mark]) => name+mark).join(", ") || "채우기"}</summary>
            <div className="mt-2 grid gap-2">
              {original?.evidence.lines?.map((line,j) => <p className="break-words text-footnote" key={j}>{quoteText(line.quote)}</p>)}
              {review.editable && <>
                <div className="flex gap-2">
                  <input className={field+" flex-1"} aria-label="제공일" type="date" value={r.day} onChange={e=>patch(i,{day:e.target.value})} />
                  <select className={field} aria-label="끼니" value={r.meal} onChange={e=>patch(i,{meal:e.target.value})}>
                    {meals.map(m=><option key={m}>{m}</option>)}
                  </select>
                </div>
                <p className="text-footnote">원문에 적힌 날짜와 끼니를 그대로 써 주세요.</p>
                <div className="flex gap-2">
                  <input className={field+" flex-1"} aria-label="날짜 원문" placeholder="예) 12/18" value={r.when} onChange={e=>patch(i,{when:e.target.value})}/>
                  <input className={field+" flex-1"} aria-label="끼니 원문" placeholder="예) 점심" value={r.label} onChange={e=>patch(i,{label:e.target.value})}/>
                </div>
                <Pairs values={r.foods} labels={["음식","표시 원문"]} onChange={foods=>patch(i,{foods})}/>
                <button type="button" style={{minHeight:44}} className="text-footnote font-semibold text-danger" onClick={()=>setRows(rows.filter((_,k)=>k!==i))}>이 끼니 제외</button>
              </>}
            </div>
          </details>
        );
      })}
      {review.editable && <>
        <button className="rounded-md bg-tint p-2 font-semibold text-accent-ink" style={{minHeight:44}} type="button" onClick={()=>setRows([...rows,editable()])}>+ 빠진 날짜·끼니 채우기</button>
        <details><summary>알레르기 번호 풀이 {legend.length}개</summary>
          <Pairs values={legend} labels={["번호","품목"]} onChange={setLegend} />
        </details>
        <details><summary>원문 보기</summary>
          {doc.chunks?.map(c=><p className="whitespace-pre-wrap break-words" key={c.index}>{c.content}</p>)}
        </details>
        {!rows.length && !legend.length && <label><input type="checkbox" checked={noMenu} onChange={e=>setNoMenu(e.target.checked)}/> 옮길 식단이 없어요</label>}
        <button type="button" style={{minHeight:44}} className="rounded-md bg-accent p-3 font-semibold text-on-accent disabled:opacity-50" disabled={save.isPending}
          onClick={()=>save.mutate()}>{save.isPending ? "저장 중" : other.length ? "이 자료가 맞아요" : "식단 확인"}</button>
        {save.isError && <p role="alert">{save.error instanceof ApiError && save.error.status===409 ?
          "자료가 바뀌었어요. 다시 열어 주세요."  :
          save.error instanceof ApiError && save.error.status===422 ? save.error.message : "저장하지 못했어요. 다시 눌러 주세요."}</p>}
      </>}
    </>
  );
  const box = "rounded-lg bg-card text-callout text-ink shadow-card";
  return trouble ? (
    <section className={"grid gap-3 " + box} style={{padding: 16, gap: 12}} aria-label="식단 확인">
      <b className="text-headline">확인할 식단이 있어요</b>
      {body}
    </section>
  ) : (
    <section className={box} aria-label="식단 확인">
      <details>
        <summary className="font-semibold" style={{padding: "14px 16px", cursor: "pointer"}}>{AGENT.schedule}가 읽은 식단
          {review.rows.every(r => r.status === "confirmed") ? <span className="ml-2 text-footnote font-normal text-ink2">확인함</span>
            : <span className="block text-footnote font-normal text-ink2">원문과 맞는지 보고, 다르면 고쳐 주세요.</span>}</summary>
        <div className="grid gap-3" style={{padding: "0 16px 16px", gap: 12}}>{body}</div>
      </details>
    </section>
  );
}

export function MenuReview({id}: {id:string}) {
  const q = useDocument(id);
  const review = q.data?.menu_review;
  if (q.isError) return <button type="button" style={{minHeight:44}} className="rounded-md bg-tint p-2 font-semibold text-accent-ink" onClick={()=>void q.refetch()}>식단 다시 불러오기</button>;
  if (q.isLoading || review?.state==="reading") return <p role="status" className="text-footnote text-ink2">식단을 읽는 중이에요. 창을 닫아도 자료에서 다시 볼 수 있어요.</p>;
  if (!q.data || !review || review.state === "empty") return null;
  const asks = review.questions;
  return <>
    {asks === null && <p role="status" className="text-footnote text-ink2">알레르기 물음을 준비하는 중이에요.</p>}
    {!!asks?.length && <AllergyQuestions key={asks.map(a=>a.item+a.foods.map(f=>f.day+f.meal+f.name)).join()} doc={q.data} questions={asks}/>}
    <Editor key={review.rows.map(r=>r.id).join()} doc={q.data} review={review}/>
  </>;
}
