import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import type { Doc, MenuQuestion, MenuReview } from "@/api/documents";
import { fmtDate } from "@/domain/datetime";

type Answer = "yes" | "no" | "unknown";
/** 이번에 누른 음식만 담아요. 누르지 않은 음식은 저장된 답 그대로거나 '아직 모름'이에요. all은 한 번에 '안 들어가요'로 바꾼 음식이에요 */
type Pick = { answers: Record<string, Answer>; all: string[] };
const NONE: Pick = { answers: {}, all: [] };
const LABEL: Record<Answer, string> = { yes: "들어가요", no: "안 들어가요", unknown: "아직 모름" };
const known = (answer: Answer | null) => answer === "yes" || answer === "no";
const answered = (q: MenuQuestion) => q.foods.every(f => known(f.answer));
const namesOf = (q: MenuQuestion) => [...new Set(q.foods.map(f => f.name))];
/** 같은 이름의 음식은 한 줄이에요. 날마다 답이 다르거나 새로 더해진 날이 있으면 '아직 모름'이에요 */
const saved = (q: MenuQuestion, name: string): Answer => {
  const all = [...new Set(q.foods.filter(f => f.name === name).map(f => f.answer))];
  return all.length === 1 && all[0] ? all[0] : "unknown";
};
const answerOf = (q: MenuQuestion, pick: Pick, name: string) => pick.answers[name] ?? saved(q, name);
/** AI가 들어갈 것 같다고 본 음식. 이름으로는 들어갈 만한데 번호가 빠진 음식(absent)도 같아요 */
const likely = (q: MenuQuestion, name: string) => q.suggested.includes(name) || q.foods.some(f => f.name === name && f.absent);

/** 모르는 음식을 '없음'으로 저장하면 알레르기가 있는 아이가 먹을 수 있어요. 그래서 누른 음식만 답이 되고, AI가 짚은 음식은 하나씩만 답할 수 있어요. */
function Item({ q, value, onChange }: { q: MenuQuestion; value: Pick; onChange: (v: Pick) => void }) {
  const names = namesOf(q);
  const absent = names.length === 1 && q.foods[0].absent;
  const single = (name: string) => names.length === 1 || likely(q, name);
  const set = (list: string[], answer: Answer, all: string[] = []) =>
    onChange({ answers: { ...value.answers, ...Object.fromEntries(list.map(n => [n, answer])) }, all });
  // 누르는 동안 줄이 움직이지 않게 저장된 답으로만 차례를 정해요. 답이 필요한 음식이 먼저예요.
  const rank = (name: string) => (known(saved(q, name)) ? 2 : 0) + (likely(q, name) ? 0 : 1);
  const rest = names.filter(n => !single(n) && answerOf(q, value, n) === "unknown");
  const undo = value.all.filter(n => answerOf(q, value, n) === "no");
  const row = (name: string) => {
    const days = q.foods.filter(f => f.name === name), now = answerOf(q, value, name);
    const text = (
      <span className="min-w-0 flex-1 break-words">{name}
        <span className="block text-footnote text-ink2">{fmtDate(days[0].day)} {days[0].meal}{days.length > 1 && ` 외 ${days.length - 1}번`}{!absent && days[0].absent && ` · ${days[0].absent}가 안 적혀 있어요`}</span>
      </span>
    );
    const state = <span className={"shrink-0 text-footnote " + (now === "yes" ? "font-semibold text-accent-ink" : now === "no" ? "text-ink2" : "font-semibold text-ink")}>{LABEL[now]}</span>;
    if (!single(name)) return (
      <label key={name} className="flex items-center gap-2" style={{ minHeight: 44 }}>
        <input type="checkbox" checked={now === "yes"} onChange={e => set([name], e.target.checked ? "yes" : "unknown", value.all)} />{text}{state}
      </label>
    );
    return (
      <div key={name} role="group" aria-label={name} className={"grid gap-2 rounded-md" + (likely(q, name) ? " bg-tint" : "")} style={{ padding: likely(q, name) ? 12 : 0 }}>
        {likely(q, name) && <b className="text-footnote text-accent-ink">들어갈 것 같아요. 꼭 확인해 주세요</b>}
        <span className="flex items-center gap-2">{text}{state}</span>
        <span className="flex flex-wrap gap-2">
          {(["yes", "no"] as const).map(a => (
            <button key={a} type="button" aria-pressed={now === a} onClick={() => set([name], now === a ? "unknown" : a, value.all)} style={{ minHeight: 44, padding: "8px 12px" }}
              className={"flex-1 rounded-md border font-semibold break-keep " + (now === a ? "border-accent bg-accent text-on-accent" : "border-sep bg-card text-ink")}>{LABEL[a]}</button>
          ))}
        </span>
      </div>
    );
  };
  return (
    <fieldset className="grid min-w-0 gap-2 rounded-md border border-line" style={{ padding: 14 }}>
      <legend className="sr-only">{q.item} 들어간 음식</legend>
      <b className="block break-keep">{absent ? `${names[0]}에 ${absent}가 안 적혀 있어요. ‘${q.item}’ 들어가나요?` : names.length === 1 ? `‘${q.item}’ 들어가나요?` : `‘${q.item}’ 들어간 음식을 골라 주세요`}</b>
      {names.sort((a, b) => rank(a) - rank(b)).map(row)}
      {(undo.length > 0 || rest.length > 0) && (
        <button type="button" style={{ minHeight: 44, padding: "8px 12px" }} className="rounded-md bg-tint font-semibold text-accent-ink break-keep"
          onClick={() => undo.length ? set(undo, "unknown") : set(rest, "no", rest)}>
          {undo.length ? `${undo.length}개 ‘안 들어가요’ 되돌리기` : rest.length === names.length ? `${rest.length}개 모두 안 들어가요` : `나머지 ${rest.length}개에는 안 들어가요`}</button>
      )}
    </fieldset>
  );
}

export function AllergyQuestions({ doc, questions }: { doc: Doc; questions: MenuQuestion[] }) {
  const qc = useQueryClient();
  const left = questions.filter(q => !answered(q)).length;
  const [open, setOpen] = useState(left > 0);
  const [picks, setPicks] = useState<Pick[]>(() => questions.map(() => NONE));
  const unknown = questions.reduce((n, q, i) => n + namesOf(q).filter(name => answerOf(q, picks[i], name) === "unknown").length, 0);
  const save = useMutation({
    mutationFn: () => api<{ menu_review: MenuReview }>(`/api/v1/documents/${doc.id}/menu/allergies`, { method: "PUT", body: JSON.stringify({
      answers: questions.map((q, i) => ({ item: q.item, foods: q.foods.map(({ day, meal, name, answer }) => ({ day, meal, name,
        answer: picks[i].answers[name] ?? answer ?? "unknown" })) })),
    }) }),
    onSuccess: data => {
      setOpen(false);
      setPicks(questions.map(() => NONE));
      qc.setQueryData(["document", doc.id], { ...doc, ...data });
      for (const key of ["overview", "meals"]) void qc.invalidateQueries({ queryKey: [key] });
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
      <p className="break-keep text-footnote text-ink2">식단표 번호만으로는 알 수 없는 음식이에요. 모르는 음식은 그대로 두세요.</p>
      {questions.map((q, i) => <Item key={q.item} q={q} value={picks[i]} onChange={v => setPicks(picks.map((p, k) => k === i ? v : p))} />)}
      {unknown > 0 && <p role="status" className="break-keep text-footnote text-ink">아직 모름 {unknown}개는 다음에 다시 물어볼게요.</p>}
      <button type="button" style={{ minHeight: 44 }} className="rounded-md bg-accent p-3 font-semibold text-on-accent disabled:opacity-50"
        disabled={save.isPending || picks.every(p => !Object.keys(p.answers).length)} onClick={() => save.mutate()}>{save.isPending ? "저장 중" : "한 번에 저장"}</button>
      <button type="button" style={{ minHeight: 44 }} className="rounded-md bg-tint p-2 font-semibold text-accent-ink" onClick={() => setOpen(false)}>나중에</button>
      {save.isError && <p role="alert">{save.error instanceof ApiError && save.error.status === 409 ?
        "식단이 바뀌었어요. 다시 열어 주세요." : "저장하지 못했어요. 다시 눌러 주세요."}</p>}
    </section>
  );
}
