import { useState } from "react";
import { useClassPhotos } from "@/api/classPhotos";
import type { ActivityItem } from "@/domain/notes";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Icon } from "@/components/Icon";
import { FaceSheet } from "./FaceSheet";
import { Pill, StepCard } from "./ui";

/** 3단계 대표 사진 1장 (시안 3-A). 고른 활동의 근거 사진 가운데, 흐린 사진과 확인할 얼굴이 남은 사진은 뺀다 */
export function CoverCard({ cid, date, items, setItems, families }: { cid: string; date: string; items: ActivityItem[]; setItems: (f: (cur: ActivityItem[]) => ActivityItem[]) => void; families?: number }) {
  const { day } = useClassPhotos(cid, date);
  const [sheet, setSheet] = useState(false);
  const cover = items.find((i) => i.cover_photo_id)?.cover_photo_id ?? null;
  const used = new Set(items.flatMap((i) => i.photo_ids ?? []));
  if (!used.size) return null;
  const review = new Set((day.data?.review ?? []).map((r) => r.photo_id));
  const all = (day.data?.items ?? []).filter((p) => used.has(p.id));
  const options = all.filter((p) => (p.status === "ready" || p.status === "published") && !review.has(p.id));
  const left = all.length - options.length;
  /* 빠진 사진 중 얼굴 확인이 남은 것은 여기서 바로 확인하러 갈 수 있다(빼는 규칙은 그대로) */
  const faces = (day.data?.review ?? []).filter((r) => used.has(r.photo_id)).length;

  /* 대표 사진은 그 사진을 근거로 한 첫 활동에 붙는다 (서버는 활동마다 cover_photo_id 하나를 받는다) */
  const choose = (id: string | null) =>
    setItems((cur) => {
      const target = id ? cur.findIndex((i) => i.photo_ids?.includes(id)) : -1;
      return cur.map((it, k) => ({ ...it, cover_photo_id: k === target ? id : null }));
    });

  return (
    <StepCard id="step-cover" title="대표 사진" tag="1장" sub={`활동 사진을 눌러 대표로 골라요. ${families ? `${families}가정 ` : "모든 가정 "}알림장 맨 위에 같이 가요. 누가 찍혔는지 특정되지 않는 사진이 좋아요.`}>
      {options.length === 0 ? (
        <p className="rounded-2xl border-[1.5px] border-dashed border-line bg-page p-4 text-footnote text-ink2">고를 수 있는 사진이 없어요. 흐린 사진과 확인할 얼굴이 남은 사진은 뺐어요. 대표 사진 없이 보내도 돼요.</p>
      ) : (
        <div className="grid grid-cols-3 gap-1.5" role="group" aria-label="대표 사진 고르기">
          {options.map((p) => {
            const on = cover === p.id;
            return (
              <button key={p.id} type="button" aria-pressed={on} aria-label={on ? "대표 사진, 누르면 뺍니다" : "대표 사진으로 고르기"} onClick={() => choose(on ? null : p.id)} className={`relative aspect-square overflow-hidden rounded-xl ${on ? "ring-[3px] ring-accent ring-inset" : ""}`}>
                <AuthPhoto photo={p} alt="" className="size-full" />
                {on && (
                  <span className="absolute left-1 top-1 inline-flex items-center gap-0.5 rounded-full bg-accent px-1.5 py-0.5 text-caption font-bold text-on-accent">
                    <Icon name="check" className="size-3" />
                    대표
                  </span>
                )}
              </button>
            );
          })}
        </div>
      )}
      <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
        {cover ? <Pill tone="ok">대표 사진을 골랐어요</Pill> : <Pill>대표 사진 없이 보내요</Pill>}
        {left > 0 && <Pill>빠진 사진 {left}장</Pill>}
        {faces > 0 && <Pill tone="warn" onClick={() => setSheet(true)}>확인할 얼굴 {faces} ›</Pill>}
      </div>
      <FaceSheet cid={cid} date={date} open={sheet} onClose={() => setSheet(false)} />
    </StepCard>
  );
}
