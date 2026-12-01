import { Link } from "react-router";
import { useClassPhotos } from "@/api/classPhotos";
import { useSetActivityPhoto } from "@/api/notes";
import { AuthPhoto } from "@/components/AuthPhoto";
import type { DailyNote } from "@/domain/notes";

/** 사진에 표시된 아이의 알림장에만 활동 사진을 붙인다. 가정 공개와는 별도 동작이다. */
export function ActivityPhotoPicker({ cid, date, note }: { cid: string; date: string; note: DailyNote }) {
  const { day } = useClassPhotos(cid, date);
  const attach = useSetActivityPhoto(cid, date);
  const candidates = (day.data?.items ?? []).filter(photo =>
    (photo.status === "ready" || photo.status === "published") &&
    photo.faces.some(face => face.child_id === note.child_id));
  const selected = note.photos?.find(photo => photo.role === "activity")?.id;

  return <section aria-label="알림장 대표 사진 고르기" className="mb-4 rounded-lg bg-card p-3 shadow-card">
    <div className="flex items-center justify-between gap-2">
      <b className="text-footnote">알림장 대표 사진</b>
      <Link to="/teacher/photos" className="text-footnote font-semibold text-accent">사진 정리하기</Link>
    </div>
    <p className="my-2 text-caption text-ink2">이 아이가 표시된 사진만 고를 수 있어요. 가정에 사진 공개하기와는 별개예요.</p>
    {day.isPending && <p role="status" className="text-footnote text-ink2">사진을 불러오고 있어요</p>}
    {day.isError && <p role="alert" className="text-footnote text-danger">사진 정리 결과를 불러오지 못했어요.</p>}
    {day.isSuccess && candidates.length === 0 && <p className="text-footnote text-ink2">이 아이가 표시된 사진이 없어요.</p>}
    {candidates.length > 0 && <ul className="grid grid-cols-3 gap-2">
      {candidates.map(photo => <li key={photo.id}>
        <button type="button" disabled={attach.isPending} aria-pressed={selected === photo.id}
          onClick={() => attach.mutate({ id: note.id, photo_id: photo.id })}
          className={`w-full overflow-hidden rounded-md text-left ${selected === photo.id ? "ring-2 ring-accent" : ""}`}>
          <AuthPhoto photo={photo} alt="활동 사진 후보" className="aspect-square w-full" />
          <span className="block px-1 py-1 text-caption font-semibold">{selected === photo.id ? "알림장에 담음" : "이 사진 담기"}</span>
        </button>
      </li>)}
    </ul>}
    {selected && <button type="button" disabled={attach.isPending} onClick={() => attach.mutate({ id: note.id, photo_id: null })}
      className="mt-2 text-footnote font-semibold text-accent">사진 빼기</button>}
    {attach.isError && <p role="alert" className="mt-2 text-footnote text-danger">사진을 알림장에 담지 못했어요. 다시 확인해 주세요.</p>}
  </section>;
}
