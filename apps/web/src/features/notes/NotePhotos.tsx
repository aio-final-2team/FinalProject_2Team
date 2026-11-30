import { useState } from "react";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Icon } from "@/components/Icon";
import type { DailyNotePhoto } from "@/domain/notes";

/** 알림장에 최종 확정된 사진. 보호자에게는 confirmed 사진만 보여 준다. */
export function NotePhotos({ photos = [], teacher = false }: { photos?: DailyNotePhoto[]; teacher?: boolean }) {
  const [open, setOpen] = useState<DailyNotePhoto | null>(null);
  const confirmed = teacher ? photos : photos.filter((photo) => !photo.review_status || photo.review_status === "confirmed");

  if (confirmed.length === 0) {
    if (!teacher) return null;
    return (
      <section className="mb-4" aria-label="알림장 사진">
        <div className="mb-2 flex items-center justify-between px-1 text-footnote font-semibold text-ink2">
          <span>알림장 사진</span>
          <span>선택 사항</span>
        </div>
        <div className="flex items-center gap-3 rounded-lg border border-dashed border-line bg-card p-4">
          <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-tint text-accent-ink"><Icon name="album" className="size-5" /></span>
          <div>
            <b className="text-callout">이 알림장에는 사진을 넣지 않았어요</b>
            <p className="mt-0.5 text-footnote leading-relaxed text-ink2">사진 없이도 내용을 확인하고 보낼 수 있어요. 사진을 넣으려면 알림장 만들기에서 먼저 확정해 주세요.</p>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section className={teacher ? "mb-4" : "mt-4"} aria-label="알림장 사진">
      {teacher && <div className="mb-2 flex items-center justify-between px-1 text-footnote font-semibold text-ink2"><span>알림장 사진</span><span>{confirmed.length}장</span></div>}
      <ul className={`grid gap-1 overflow-hidden rounded-xl ${confirmed.length === 1 ? "grid-cols-1" : "grid-cols-2"}`}>
        {confirmed.map((photo, index) => (
          <li key={photo.id}>
            <button type="button" onClick={() => setOpen(photo)} className="relative block w-full overflow-hidden bg-fill active:opacity-90" aria-label={`알림장 사진 ${index + 1} 크게 보기`}>
              <AuthPhoto photo={photo} alt={photo.alt || `알림장 사진 ${index + 1}`} className={confirmed.length === 1 ? "aspect-[4/3] w-full" : "aspect-square w-full"} />
              {teacher && photo.review_status === "needs_check" && <span className="absolute left-2 top-2 rounded-full bg-card/95 px-2 py-1 text-caption font-bold text-accent-ink">확인 필요</span>}
            </button>
          </li>
        ))}
      </ul>
      {open && (
        <div role="dialog" aria-modal="true" aria-label="알림장 사진 크게 보기" className="fixed inset-0 z-[80] grid place-items-center bg-ink/95 p-4" onClick={() => setOpen(null)}>
          <button type="button" onClick={() => setOpen(null)} className="absolute right-4 top-[max(16px,env(safe-area-inset-top))] grid size-11 place-items-center rounded-full bg-card text-ink" aria-label="닫기">×</button>
          <AuthPhoto photo={open} alt={open.alt || "알림장 사진"} fit="contain" className="max-h-full max-w-full rounded-xl" />
        </div>
      )}
    </section>
  );
}
