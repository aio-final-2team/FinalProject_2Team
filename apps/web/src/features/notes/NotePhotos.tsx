import { useState } from "react";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Icon } from "@/components/Icon";
import type { DailyNotePhoto } from "@/domain/notes";

/** 알림장 입력에 저장되어 최종 응답으로 내려온 대표 사진. 보호자는 발송된 자기 아이 알림장의 사진만 받는다.
 * 선생님 화면은 글 확인이 중심이라 64px 작은 칸으로 보여 주고, 누르면 크게 본다(12/02 시안 3A). 학부모 화면은 그대로 */
export function NotePhotos({ photos = [], teacher = false }: { photos?: DailyNotePhoto[]; teacher?: boolean }) {
  const [open, setOpen] = useState<DailyNotePhoto | null>(null);
  const confirmed = photos;

  if (confirmed.length === 0) {
    if (!teacher) return null;
    return (
      <section className="mb-4" aria-label="알림장 사진">
        <div className="mb-2 flex items-center justify-between px-1 text-footnote font-semibold text-ink2">
          <span>알림장 사진</span>
          <span>선택 사항</span>
        </div>
        <div className="flex items-center gap-3 rounded-lg border border-dashed border-line bg-card p-4">
          <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-tint text-accent-ink"><Icon name="photo" className="size-5" /></span>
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
      <ul className={teacher ? "flex flex-wrap gap-1.5" : `grid gap-1 overflow-hidden rounded-xl ${confirmed.length === 1 ? "grid-cols-1" : "grid-cols-2"}`}>
        {confirmed.map((photo, index) => (
          <li key={photo.photo_id}>
            <button type="button" onClick={() => setOpen(photo)} className={`relative block overflow-hidden bg-fill active:opacity-90 ${teacher ? "size-16 rounded-xl" : "w-full"}`} aria-label={`알림장 사진 ${index + 1} 크게 보기`}>
              <AuthPhoto photo={photo} alt={photo.caption || `알림장 사진 ${index + 1}`} className={teacher ? "size-16" : confirmed.length === 1 ? "aspect-[4/3] w-full" : "aspect-square w-full"} />
            </button>
            {/* 학부모 쪽: 사진 아래에 활동 제목(서버 caption = 그 활동의 제목) */}
            {!teacher && photo.caption && <p className="mt-1 px-0.5 text-footnote font-semibold text-ink2">{photo.caption}</p>}
          </li>
        ))}
      </ul>
      {open && (
        <div role="dialog" aria-modal="true" aria-label="알림장 사진 크게 보기" className="fixed inset-0 z-[80] grid place-items-center bg-ink/95 p-4" onClick={() => setOpen(null)}>
          <button type="button" onClick={() => setOpen(null)} className="absolute right-4 top-[max(16px,env(safe-area-inset-top))] grid size-11 place-items-center rounded-full bg-card text-ink" aria-label="닫기">×</button>
          <AuthPhoto photo={open} alt={open.caption || "알림장 사진"} fit="contain" className="max-h-full max-w-full rounded-xl" />
        </div>
      )}
    </section>
  );
}
