import { useState } from "react";
import { useClassPhotos } from "@/api/classPhotos";
import type { ActivityItem } from "@/domain/notes";
import { AuthPhoto } from "@/components/AuthPhoto";
import { AiLine, EvidenceChip } from "@/components/AiNote";
import { Dock, PrimaryButton } from "@/components/Dock";
import { StepCard } from "./ui";

const FIELD = "w-full rounded-md border-[1.5px] border-line bg-card px-3 text-body outline-none focus:border-accent focus:shadow-[0_0_0_3px_var(--tint)]";
const SRC: Record<string, string> = { photo: "사진", teacher_text: "선생님 메모", daily_record: "관찰 기록", teacher: "선생님" };

/**
 * 사진 AI 후보 고르기 (12/04 시안 2). 실제로 한 활동만 고르고 고친다. 대표 사진은 후보의 사진 위 '대표' 표시(하루 1장, 반 모든 가정 공통).
 * 흐린 사진과 확인할 얼굴이 남은 사진은 대표로 고를 수 없다(이전 대표 사진 단계와 같은 규칙).
 */
export function PickCard({ cid, date, cands, families, initial, onConfirm, onBack }: { cid: string; date: string; cands: ActivityItem[]; families: number; initial: ActivityItem[]; onConfirm: (items: ActivityItem[]) => void; onBack: () => void }) {
  const { day } = useClassPhotos(cid, date);
  const same = (a: ActivityItem, b: ActivityItem) => a.title === b.title;
  const [on, setOn] = useState<number[]>(() => cands.map((c, i) => (initial.some((x) => same(x, c)) ? i : -1)).filter((i) => i >= 0));
  const [texts, setTexts] = useState<string[]>(() => cands.map((c) => initial.find((x) => same(x, c))?.text ?? c.text));
  const [editing, setEditing] = useState<number | null>(null);
  const [cover, setCover] = useState<string | null>(() => initial.find((x) => x.cover_photo_id)?.cover_photo_id ?? null);
  const photoOf = (id: string) => day.data?.items.find((p) => p.id === id);
  const reviewIds = new Set((day.data?.review ?? []).map((r) => r.photo_id));
  const coverOk = (id: string) => { const p = photoOf(id); return !!p && (p.status === "ready" || p.status === "published") && !reviewIds.has(id); };
  const toggle = (i: number) => setOn((cur) => (cur.includes(i) ? cur.filter((x) => x !== i) : [...cur, i]));
  const empty = on.some((i) => !texts[i].trim());
  /* 대표 사진은 고른 활동의 사진 중 1장을 꼭 고른다(12/04 성주). 고를 수 있는 사진이 하나도 없으면 없이 간다 */
  const needCover = on.some((i) => cands[i].photo_ids?.some(coverOk));
  const coverMissing = needCover && !(cover && on.some((i) => cands[i].photo_ids?.includes(cover)));
  const confirm = () =>
    onConfirm(
      on.sort((a, b) => a - b).map((i) => {
        const c = cands[i];
        return {
          ...c,
          text: texts[i].trim(),
          confirmed: true,
          sources: c.confirmed ? c.sources : [...new Set([...c.sources, "teacher" as const])],
          cover_photo_id: cover && c.photo_ids?.includes(cover) ? cover : null,
        };
      }),
    );

  return (
    <>
      <button type="button" onClick={onBack} className="mt-3 inline-flex h-8 items-center text-footnote font-semibold text-accent-ink">‹ 오늘 모인 자료</button>
      <StepCard id="step-pick" title="사진 속 활동" tag={`후보 ${cands.length}`}>
        <AiLine who="사진 AI" to="선생님" className="mb-1">사진과 관찰 기록을 바탕으로 활동 글 후보 {cands.length}개를 만들었어요.</AiLine>
        <p className="mb-2.5 text-footnote text-ink2">실제로 한 활동을 고르고, 그 사진 중 대표 사진 1장을 눌러 주세요.</p>
        <div className="grid gap-2">
          {cands.map((c, i) => {
            const picked = on.includes(i);
            return (
              <div key={i} className={`rounded-2xl border-[1.5px] p-3 ${picked ? "border-accent bg-tint" : "border-line bg-card"}`}>
                <div className="flex items-start gap-2.5">
                  <input type="checkbox" aria-label={`${c.title} 고르기`} checked={picked} onChange={() => toggle(i)} className="mt-0.5 size-5 shrink-0 accent-[var(--accent)]" />
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <b className="text-callout">{c.title}</b>
                      <button type="button" onClick={() => { setEditing(editing === i ? null : i); if (!picked) toggle(i); }} className="shrink-0 text-footnote font-semibold text-accent-ink">{editing === i ? "다 고쳤어요" : "고치기"}</button>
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
                          const ok = coverOk(id);
                          return (
                            <button key={id} type="button" disabled={!ok} aria-pressed={isCover} aria-label={isCover ? "대표 사진, 누르면 뺍니다" : ok ? "대표 사진으로 고르기" : "흐리거나 확인할 얼굴이 있어 대표 사진으로 쓸 수 없어요"}
                              onClick={() => { setCover(isCover ? null : id); if (!isCover && !picked) toggle(i); }}
                              className={`relative size-14 overflow-hidden rounded-lg ${isCover ? "ring-[3px] ring-inset ring-accent" : ""} ${ok ? "" : "opacity-40"}`}>
                              <AuthPhoto photo={p} alt="" className="size-full" />
                              {isCover && <span className="absolute left-0.5 top-0.5 rounded-full bg-accent px-1.5 text-caption font-bold text-on-accent">대표</span>}
                            </button>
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
      <Dock reason={!on.length ? "실제로 한 활동을 골라 주세요" : empty ? "내용이 빈 활동이 있어요" : coverMissing ? "대표 사진 1장을 골라 주세요" : undefined}>
        <p className="text-center text-footnote font-semibold text-ink2">
          {cover ? `대표 사진은 ${families}가정 알림장에 같이 가요 · 누가 찍혔는지 특정되지 않는 사진으로` : "고른 활동의 사진을 눌러 대표 사진 1장을 골라요"}
        </p>
        <PrimaryButton disabled={!on.length || empty || coverMissing} onClick={confirm}>{on.length ? `${on.length}개 활동 확정` : "활동을 골라 주세요"}</PrimaryButton>
      </Dock>
    </>
  );
}
