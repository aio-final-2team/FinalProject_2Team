import { useState } from "react";
import { useClassPhotos } from "@/api/classPhotos";
import type { ActivityItem } from "@/domain/notes";
import { AuthPhoto } from "@/components/AuthPhoto";
import { EvidenceChip } from "@/components/AiNote";
import { Dock, PrimaryButton, SubButton } from "@/components/Dock";
import { StepCard } from "./ui";
import { Icon } from "@/components/Icon";

const FIELD = "w-full rounded-md border-[1.5px] border-line bg-card px-3 text-body outline-none focus:border-accent focus:shadow-[0_0_0_3px_var(--tint)]";
const SRC: Record<string, string> = { photo: "사진", teacher_text: "선생님 메모", daily_record: "관찰 기록", teacher: "선생님" };

/**
 * 사진 AI 후보 고르기 (12/04 시안 2). 실제로 한 활동만 고르고 고친다. 대표 사진은 후보의 사진 위 '대표' 표시(하루 1장, 반 모든 가정 공통).
 * 흐린 사진과 확인할 얼굴이 남은 사진은 대표로 고를 수 없다(이전 대표 사진 단계와 같은 규칙).
 */
export function PickCard({ cid, date, cands, cover, initial, onConfirm, onBack, inputs }: { cid: string; date: string; cands: ActivityItem[]; cover?: string | null; initial: ActivityItem[]; onConfirm: (items: ActivityItem[]) => void; onBack: () => void; /** 사진 AI에 실제로 넘긴 자료(근거 칩) */ inputs?: { photos: number; memo: boolean; records: number } }) {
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
      {/* 12/07 성주: 글 겹침 줄이기 · AI가 무엇을 보고 만들었는지 · 한눈에 비교. 안내 한 줄은 아래 고정 칸 잠긴 이유가 맡는다 */}
      <StepCard id="step-pick" title="사진 속 활동" tag={`후보 ${cands.length}개`} hideHead>
        {inputs && (
          <div className="mb-3 flex flex-wrap items-center gap-1" aria-label="사진 AI가 본 자료">
            <span className="mr-1 text-caption font-bold text-ink2">사진 AI가 본 자료</span>
            {inputs.photos > 0 && <EvidenceChip>사진 {inputs.photos}장</EvidenceChip>}
            {inputs.memo && <EvidenceChip>선생님 메모</EvidenceChip>}
            {inputs.records > 0 && <EvidenceChip>관찰 기록 {inputs.records}명</EvidenceChip>}
          </div>
        )}
        <ul className="grid gap-2" aria-label="활동 후보">
          {cands.map((c, i) => {
            const picked = on.includes(i);
            const photos = (c.photo_ids ?? []).map(photoOf).filter(Boolean) as NonNullable<ReturnType<typeof photoOf>>[];
            return (
              /* 카드 어디를 눌러도 고르기. 고치기·입력칸은 따로 */
              <li key={i} style={{ "--i": i } as React.CSSProperties} className={`m-enter rounded-2xl border-[1.5px] transition-colors duration-200 ${picked ? "border-accent bg-tint" : "border-line bg-card"}`}>
                <div role="checkbox" aria-checked={picked} aria-label={`${c.title} 고르기`} tabIndex={0} onClick={() => toggle(i)} onKeyDown={(e) => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); toggle(i); } }} className="flex cursor-pointer gap-3 p-3">
                  <span className={`mt-0.5 grid size-5 shrink-0 place-items-center rounded-[6px] border-2 transition-colors duration-150 ${picked ? "border-accent bg-accent text-on-accent" : "border-line bg-card"}`}>{picked && <Icon name="check" className="size-3.5" />}</span>
                  <div className="min-w-0 flex-1">
                    <b className="block text-callout">{c.title}</b>
                    {editing !== i && <p className="mt-0.5 line-clamp-2 text-footnote text-ink text-pretty">{texts[i]}</p>}
                    <div className="mt-2 flex flex-wrap items-center gap-1">
                      {c.sources.map((s) => (
                        <EvidenceChip key={s}>{SRC[s] ?? s}{s === "photo" && c.photo_ids?.length ? ` ${c.photo_ids.length}장` : ""}</EvidenceChip>
                      ))}
                    </div>
                  </div>
                  {photos.length > 0 && (
                    <span className="relative size-16 shrink-0 overflow-hidden rounded-lg" aria-label={`관련 사진 ${photos.length}장`}>
                      <AuthPhoto photo={photos[0]} alt="" className="size-full" />
                      {cover && c.photo_ids?.includes(cover) && <span className="absolute left-0.5 top-0.5 rounded-[6px] bg-accent px-1.5 text-caption font-bold text-on-accent">대표</span>}
                      {photos.length > 1 && <span className="absolute bottom-0.5 right-0.5 rounded-[6px] bg-ink/75 px-1.5 text-caption font-bold text-card">+{photos.length - 1}</span>}
                    </span>
                  )}
                </div>
                <div className="flex items-center justify-end border-t border-sep/70 px-3">
                  {editing === i ? (
                    <div className="grid w-full gap-2 py-2.5">
                      <textarea autoFocus value={texts[i]} rows={3} maxLength={500} aria-label={`${c.title} 고치기`} onChange={(e) => { const v = e.target.value; setTexts((t) => t.map((x, k) => (k === i ? v : x))); }} className={`${FIELD} resize-none py-2`} />
                      <button type="button" onClick={() => setEditing(null)} className="ml-auto inline-flex min-h-11 items-center text-callout font-semibold text-accent active:opacity-70">다 고쳤어요</button>
                    </div>
                  ) : (
                    <button type="button" onClick={() => { setEditing(i); if (!picked) toggle(i); }} className="inline-flex min-h-11 items-center gap-1 text-footnote font-semibold text-accent active:opacity-70"><Icon name="write" className="size-4" />고치기</button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      </StepCard>
      <Dock reason={!on.length ? "오늘 한 활동을 1개 이상 골라 주세요" : empty ? "내용이 빈 활동이 있어요" : undefined}>
        <div className="grid grid-cols-[1fr_2fr] gap-2">
          <SubButton tone="gray" className="h-[52px]" onClick={onBack}>이전</SubButton>
          <PrimaryButton disabled={!on.length || empty} onClick={confirm}>{on.length ? `${on.length}개 활동 확정` : "활동 확정"}</PrimaryButton>
        </div>
      </Dock>
    </>
  );
}
