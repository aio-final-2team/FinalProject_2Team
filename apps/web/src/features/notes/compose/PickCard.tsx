import { useState } from "react";
import { useClassPhotos } from "@/api/classPhotos";
import type { ActivityItem } from "@/domain/notes";
import { AuthPhoto } from "@/components/AuthPhoto";
import { AiLine, EvidenceChip } from "@/components/AiNote";
import { Dock, PrimaryButton } from "@/components/Dock";
import { StepBack, StepCard } from "./ui";

const FIELD = "w-full rounded-md border-[1.5px] border-line bg-card px-3 text-body outline-none focus:border-accent focus:shadow-[0_0_0_3px_var(--tint)]";
const SRC: Record<string, string> = { photo: "사진", teacher_text: "선생님 메모", daily_record: "관찰 기록", teacher: "선생님" };

/**
 * 사진 AI 후보 고르기 (12/04 시안 2). 실제로 한 활동만 고르고 고친다. 대표 사진은 후보의 사진 위 '대표' 표시(하루 1장, 반 모든 가정 공통).
 * 흐린 사진과 확인할 얼굴이 남은 사진은 대표로 고를 수 없다(이전 대표 사진 단계와 같은 규칙).
 */
export function PickCard({ cid, date, cands, cover, initial, onConfirm, onBack }: { cid: string; date: string; cands: ActivityItem[]; cover?: string | null; initial: ActivityItem[]; onConfirm: (items: ActivityItem[]) => void; onBack: () => void }) {
  const { day } = useClassPhotos(cid, date);
  const same = (a: ActivityItem, b: ActivityItem) => a.title === b.title;
  const [on, setOn] = useState<number[]>(() => cands.map((c, i) => (initial.some((x) => same(x, c)) ? i : -1)).filter((i) => i >= 0));
  const [texts, setTexts] = useState<string[]>(() => cands.map((c) => initial.find((x) => same(x, c))?.text ?? c.text));
  const [editing, setEditing] = useState<number | null>(null);
  const photoOf = (id: string) => day.data?.items.find((p) => p.id === id);
  const toggle = (i: number) => setOn((cur) => (cur.includes(i) ? cur.filter((x) => x !== i) : [...cur, i]));
  const empty = on.some((i) => !texts[i].trim());
  const confirm = () =>
    onConfirm(
      on.sort((a, b) => a - b).map((i) => {
        const c = cands[i];
        return {
          ...c,
          text: texts[i].trim(),
          confirmed: true,
          sources: c.confirmed ? c.sources : [...new Set([...c.sources, "teacher" as const])],
          cover_photo_id: null,
        };
      }),
    );

  return (
    <>
      <StepBack onClick={onBack}>오늘 모인 자료</StepBack>
      <StepCard id="step-pick" title="사진 속 활동" tag={`후보 ${cands.length}개`}>
        <AiLine who="사진 AI" className="mb-1">사진과 관찰 기록을 바탕으로 활동 글 후보 {cands.length}개를 만들었어요.</AiLine>
        <p className="mb-2.5 text-footnote text-ink2">오늘 실제로 한 활동을 고르고, 다른 부분은 고쳐 주세요.</p>
        <div className="grid gap-2">
          {cands.map((c, i) => {
            const picked = on.includes(i);
            return (
              /* 사진 AI 후보가 도착하면 카드마다 차례로 들어온다. 고르면 테두리·바탕이 부드럽게 바뀐다 */
              <div key={i} style={{ "--i": i } as React.CSSProperties} className={`m-enter rounded-2xl border-[1.5px] p-3 transition-colors duration-200 ${picked ? "border-accent bg-tint" : "border-line bg-card"}`}>
                <div className="flex items-start gap-2.5">
                  <input type="checkbox" aria-label={`${c.title} 고르기`} checked={picked} onChange={() => toggle(i)} className="mt-0.5 size-5 shrink-0 accent-[var(--accent)]" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <b className="text-callout">{c.title}</b>
                      <button type="button" onClick={() => { setEditing(editing === i ? null : i); if (!picked) toggle(i); }} className="-my-2.5 inline-flex min-h-11 shrink-0 items-center text-callout font-semibold text-accent active:opacity-70">{editing === i ? "다 고쳤어요" : "고치기"}</button>
                    </div>
                    {editing === i ? (
                      <textarea autoFocus value={texts[i]} rows={3} maxLength={500} aria-label={`${c.title} 고치기`} onChange={(e) => { const v = e.target.value; setTexts((t) => t.map((x, k) => (k === i ? v : x))); }} className={`${FIELD} mt-1 resize-none py-2`} />
                    ) : (
                      <p className="mt-0.5 text-body text-pretty">{texts[i]}</p>
                    )}
                    {!!c.photo_ids?.length && (
                      <div className="mt-2 flex flex-wrap gap-1.5" role="group" aria-label={`${c.title} 사진 · 누르면 대표 사진`}>
                        {c.photo_ids.map((id) => {
                          const p = photoOf(id);
                          if (!p) return null;
                          const isCover = cover === id;
                          return (
                            <span key={id} className={`relative size-14 overflow-hidden rounded-lg ${isCover ? "ring-[3px] ring-inset ring-accent" : ""}`}>
                              <AuthPhoto photo={p} alt="" className="size-full" />
                              {isCover && <span className="absolute left-0.5 top-0.5 rounded-[6px] bg-accent px-1.5 text-caption font-bold text-on-accent">대표</span>}
                            </span>
                          );
                        })}
                      </div>
                    )}
                    <div className="mt-2 flex flex-wrap gap-1">
                      {c.sources.map((s) => (
                        <EvidenceChip key={s}>{SRC[s] ?? s}{s === "photo" && c.photo_ids?.length ? ` ${c.photo_ids.length}장` : ""}</EvidenceChip>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </StepCard>
      <Dock reason={!on.length ? "오늘 한 활동을 1개 이상 골라 주세요" : empty ? "내용이 빈 활동이 있어요" : undefined}>
        <PrimaryButton disabled={!on.length || empty} onClick={confirm}>{on.length ? `${on.length}개 활동 확정` : "활동 확정"}</PrimaryButton>
      </Dock>
    </>
  );
}
