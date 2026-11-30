import { useAiPhotoBatch } from "@/api/virtualPhotos";
import { NotePhotoImg } from "@/components/NotePhotoImg";
import { useNotePhotoSelection } from "./selection";

/** 선생님이 확정한 대표 사진을 보낼 때·아이별 확인 때 보여 준다. 확정 전이면 사진 없이 가는 것을 알린다 */
export function ConfirmedPhotos({ cid, date, compact = false }: { cid: string; date: string; compact?: boolean }) {
  const [sel] = useNotePhotoSelection(cid, date);
  const photos = useAiPhotoBatch(date).data;
  const rep = sel.confirmed ? photos?.find((p) => p.id === sel.repId) : undefined;

  if (!rep) {
    return <p className={`rounded-lg bg-g px-3 text-footnote text-ink2 ${compact ? "py-2" : "py-2.5"}`}>대표 사진 없이 가요. 알림장 만들기의 오늘 사진에서 확정하면 함께 가요.</p>;
  }
  return (
    <section aria-label="함께 보낼 대표 사진" className={`grid items-center gap-3 rounded-lg bg-g p-3 ${compact ? "grid-cols-[72px_1fr]" : "grid-cols-[96px_1fr]"}`}>
      <NotePhotoImg url={rep.url} alt="오늘 활동 대표 사진" className="aspect-[4/3] w-full rounded-md" />
      <div>
        <b className="text-callout">대표 사진 · 활동 1장</b>
        <p className="mt-0.5 text-footnote leading-relaxed text-ink2">선생님이 확인한 사진이에요. 식단 사진과 함께 가요.</p>
      </div>
    </section>
  );
}
