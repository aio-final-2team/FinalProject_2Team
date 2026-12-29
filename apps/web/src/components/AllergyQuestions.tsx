import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import type { Doc, MenuQuestion, MenuReview } from "@/api/documents";
import { fmtDate } from "@/domain/datetime";

type Pick = { names: string[]; unknown: boolean };
const answered = (q: MenuQuestion) => q.foods.every(f => f.answer);
const start = (q: MenuQuestion): Pick => ({
  names: [...new Set(q.foods.filter(f => f.answer === "yes").map(f => f.name))],
  unknown: q.foods.some(f => f.answer === "unknown"),
});

/** 같은 이름의 음식은 한 줄로 묶어요. 추천은 위에 두고 표시만 해요. 미리 고르거나 접어 두면 안 본 음식이 '없음'으로 저장돼요. */
function Item({ q, value, onChange }: { q: MenuQuestion; value: Pick; onChange: (v: Pick) => void }) {
  const names = [...new Set(q.foods.map(f => f.name))];
  const absent = names.length === 1 && q.foods[0].absent;
  // 답한 뒤에 더해진 음식은 빈칸이 '안 들어감'으로 답한 것과 똑같아 보여요. 맨 위에 두고 표시해요.
  const waiting = (name: string) => q.foods.some(f => f.answer) && q.foods.some(f => f.name === name && !f.answer);
  const last = (name: string) => waiting(name) ? -1 : Number(!q.suggested.includes(name));
  const row = (name: string) => {
    const days = q.foods.filter(f => f.name === name);
    return (
      <label key={name} className="flex items-center gap-2" style={{ minHeight: 44 }}>
        <input type="checkbox" checked={value.names.includes(name)} onChange={e => onChange({ unknown: false,
          names: e.target.checked ? [...value.names, name] : value.names.filter(n => n !== name) })} />
        <span className="min-w-0 flex-1 break-words">{absent ? "들어가요" : name}
          <span className="block text-footnote text-ink2">{fmtDate(days[0].day)} {days[0].meal}{days.length > 1 && ` 외 ${days.length - 1}번`}{!absent && days[0].absent && ` · ${days[0].absent}가 안 적혀 있어요`}</span>
        </span>
        {waiting(name) && <span className="shrink-0 rounded-full bg-tint text-footnote font-semibold text-accent-ink" style={{ padding: "2px 8px" }}>답이 필요해요</span>}
        {q.suggested.includes(name) && <span className="shrink-0 rounded-full bg-tint text-footnote font-semibold text-accent-ink" style={{ padding: "2px 8px" }}>추천</span>}
      </label>
    );
  };
  return (
    <fieldset className="min-w-0 rounded-md border border-line" style={{ padding: 14 }}>
      <legend className="sr-only">{q.item} 들어간 음식</legend>
      <b className="block break-keep" style={{ marginBottom: 4 }}>{absent ? `${names[0]}에 ${absent}가 안 적혀 있어요. ‘${q.item}’ 들어가나요?` : `‘${q.item}’ 들어간 음식을 골라 주세요`}</b>
      {names.sort((a, b) => last(a) - last(b)).map(row)}
      <label className="flex items-center gap-2 text-ink2" style={{ minHeight: 44 }}>
        <input type="checkbox" checked={value.unknown} onChange={e => onChange({ names: [], unknown: e.target.checked })} />모르겠어요
      </label>
    </fieldset>
  );
}

export function AllergyQuestions({ doc, questions }: { doc: Doc; questions: MenuQuestion[] }) {
  const qc = useQueryClient();
  const left = questions.filter(q => !answered(q)).length;
  const [open, setOpen] = useState(left > 0);
  const [picks, setPicks] = useState(() => questions.map(start));
  const save = useMutation({
    mutationFn: () => api<{ menu_review: MenuReview }>(`/api/v1/documents/${doc.id}/menu/allergies`, { method: "PUT", body: JSON.stringify({
      answers: questions.map((q, i) => ({ item: q.item, foods: q.foods.map(({ day, meal, name }) => ({ day, meal, name,
        answer: picks[i].unknown ? "unknown" : picks[i].names.includes(name) ? "yes" : "no" })) })),
    }) }),
    onSuccess: data => {
      setOpen(false);
      qc.setQueryData(["document", doc.id], { ...doc, ...data });
      void qc.invalidateQueries({ queryKey: ["overview"] });
    },
  });
  if (!open) return (
    <button type="button" className="rounded-lg bg-card text-left text-callout text-ink" style={{ minHeight: 44, padding: "12px 16px" }} onClick={() => setOpen(true)}>
      <b>{left ? `알레르기 물음 ${left}개` : "알레르기 확인함"}</b> · {left ? "답하기" : "다시 보기"}
    </button>
  );
  return (
    <section className="grid gap-3 rounded-lg bg-card p-3 text-callout text-ink" style={{ padding: 16, gap: 12 }} aria-label="알레르기 확인">
      <b className="text-headline">알레르기 확인 {questions.length}개</b>
      <p className="break-keep text-footnote text-ink2">식단표 번호만으로는 알 수 없는 음식이에요. 고르지 않은 음식은 안 들어간 것으로 저장해요.</p>
      {questions.map((q, i) => <Item key={q.item} q={q} value={picks[i]} onChange={v => setPicks(picks.map((p, k) => k === i ? v : p))} />)}
      <button type="button" style={{ minHeight: 44 }} className="rounded-md bg-accent p-3 font-semibold text-on-accent disabled:opacity-50" disabled={save.isPending}
        onClick={() => save.mutate()}>{save.isPending ? "저장 중" : "한 번에 저장"}</button>
      <button type="button" style={{ minHeight: 44 }} className="rounded-md bg-tint p-2 font-semibold text-accent-ink" onClick={() => setOpen(false)}>나중에</button>
      {save.isError && <p role="alert">{save.error instanceof ApiError && save.error.status === 409 ?
        "식단이 바뀌었어요. 다시 열어 주세요." : "저장하지 못했어요. 다시 눌러 주세요."}</p>}
    </section>
  );
}
