import { useState } from "react";
import type { DailyNotePhoto } from "@/domain/notes";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Sheet } from "@/components/Sheet";

/** 확인 화면 위쪽: 알림장 만들기에서 고른 대표 사진을 다시 보여 준다. 없으면 아무것도 그리지 않는다 */
export function CoverSummary({ photos }: { photos?: DailyNotePhoto[] }) {
  const [open, setOpen] = useState(false);
  const cover = photos?.[0];
  if (!cover) return null;
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} className="mt-3 flex w-full items-center gap-3 rounded-[22px] bg-card p-3 text-left shadow-card active:scale-[.99]">
        <AuthPhoto photo={cover} alt="" className="size-14 shrink-0 rounded-xl" />
        <span className="min-w-0 flex-1">
          <b className="block text-callout">대표 사진{photos!.length > 1 ? ` ${photos!.length}장` : ""}</b>
          <span className="block truncate text-footnote text-ink2">{cover.caption || "모든 가정 알림장 맨 위에 보여요"}</span>
        </span>
        <span className="shrink-0 text-footnote font-semibold text-accent-ink">크게 보기</span>
      </button>
      <Sheet open={open} onClose={() => setOpen(false)} title="대표 사진">
        <AuthPhoto photo={cover} alt={cover.caption || "대표 사진"} fit="contain" className="max-h-[56dvh] w-full rounded-2xl bg-g" />
        <p className="text-footnote text-ink2">보내면 모든 가정 알림장 맨 위에 이 사진이 보여요.</p>
      </Sheet>
    </>
  );
}
