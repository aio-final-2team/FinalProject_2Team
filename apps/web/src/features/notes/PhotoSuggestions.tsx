import { Icon } from "@/components/Icon";

/**
 * 오늘 알림장 만들기의 '사진에서 찾은 활동 제안' 자리.
 * 사진 AI와 알림장 사진 칸이 서버에 아직 없어서(연결 예정) 영역만 준비해 둔다. 가상 사진은 쓰지 않는다.
 * 연결되면 이 자리에 오늘 사진에서 찾은 활동이 제안으로 나오고, 선생님이 확인한 것만 알림장에 들어간다.
 */
export function PhotoSuggestions({ inline = false }: { inline?: boolean }) {
  if (inline)
    return (
      <div aria-label="사진에서 찾은 활동 제안" role="note" className="mt-2 flex items-center gap-2 rounded-md border border-dashed border-line bg-card px-3 py-2 text-footnote text-ink2">
        <Icon name="photo" className="size-4 shrink-0" />
        <span className="min-w-0 flex-1">사진에서 찾은 활동 제안</span>
        <span className="rounded-full bg-fill px-2 py-0.5 text-caption font-bold">연결 예정</span>
      </div>
    );
  return (
    <section className="mt-4" aria-label="사진에서 찾은 활동 제안">
      <div className="mb-2 flex items-center justify-between px-1 text-footnote font-semibold text-ink2">
        <span>사진에서 찾은 활동 제안</span>
        <span className="rounded-full bg-fill px-2 py-0.5 text-caption font-bold text-ink2">연결 예정</span>
      </div>
      <div className="flex items-center gap-3 rounded-lg border border-dashed border-line bg-card p-4">
        <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-tint text-accent-ink"><Icon name="photo" className="size-5" /></span>
        <p className="text-footnote leading-relaxed text-ink2">오늘 사진에서 찾은 활동을 여기서 제안해요. 선생님이 확인한 활동만 알림장에 들어가요.</p>
      </div>
    </section>
  );
}
