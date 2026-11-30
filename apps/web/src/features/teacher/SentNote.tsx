import { useNavigate } from "react-router";
import { usePhotoUrl, usePosts } from "@/api/feed";
import { useNextMeal } from "@/api/meals";
import { useMealPhoto } from "@/api/mealPhotos";
import { useNotes } from "@/api/notes";
import { useSession } from "@/app/session";
import { AuthPhoto } from "@/components/AuthPhoto";
import { NotePhotoImg } from "@/components/NotePhotoImg";
import { useAiPhotoBatch } from "@/api/virtualPhotos";
import { useNotePhotoSelection } from "@/features/notes/photos/selection";
import { SubButton } from "@/components/Dock";
import { Icon } from "@/components/Icon";
import { noMd, todayKST } from "@/domain/notes";

/** 알림장 식사 줄 "점심: … / 오후 간식: …"을 점심·간식으로 나눈다 */
const splitMeal = (value: string) => {
  const [lunch, snack] = noMd(value).split(/\s*\/\s*(?=오후\s*간식)/);
  return { lunch: (lunch ?? "").replace(/^점심\s*[:：]\s*/, "").trim(), snack: (snack ?? "").replace(/^오후\s*간식\s*[:：]\s*/, "").trim() };
};

export type NoteState = { title: string; sub: string; action: string };

/**
 * 홈의 중심 카드: 오늘 보낸 알림장 내용(오늘의 이야기·준비물·식사·대표 사진).
 * 아직 다 보내지 않았으면 지금 상태와 다음 행동 하나를 보인다. 알림장 쓰기는 아래 '알림장' 탭이 맡는다.
 */
export function SentNote({ state, allSent, sentCount }: { state: NoteState; allSent: boolean; sentCount: number }) {
  const nav = useNavigate();
  const { user } = useSession();
  const date = todayKST();
  const notes = useNotes(user?.classroom_ids[0], date).data;
  const note = notes?.find((n) => n.status === "sent");

  const docMeal = useNextMeal(date).data;
  const mealPhoto = useMealPhoto(docMeal?.date).data;
  /* 임시: 알림장에 대표 사진이 오기 전에는 팀 서버 원 소식에 올라온 가장 최근 사진을 '임시 사진'으로 보인다 */
  const posts = usePosts(user ? { kind: "org", id: user.org_id } : undefined).data;
  const tempPhoto = (posts ?? []).filter((p) => p.status === "published" && p.photos.length > 0).sort((a, b) => b.created_at.localeCompare(a.created_at))[0]?.photos[0];
  const mealSrc = usePhotoUrl(mealPhoto?.file_url ?? "").data;

  if (!allSent || !note) {
    return (
      <section aria-label="오늘 알림장" className="rounded-[24px] border-[1.5px] border-accent bg-card p-4 shadow-card">
        <span className="inline-flex rounded-full bg-tint px-2.5 py-1 text-caption font-bold text-accent-ink">오늘 알림장</span>
        <h2 className="mt-2 text-headline font-bold">{state.title}</h2>
        <p className="mt-1.5 text-footnote leading-relaxed text-ink2">{state.sub}</p>
        <SubButton className="mt-3 w-full rounded-lg" onClick={() => nav("/teacher/notes?tab=notes")}>{state.action}</SubButton>
      </section>
    );
  }

  const items = note.content.items;
  const childLine = items.find((i) => i.key === "child")?.value;
  const story = items.filter((i) => i.key === "day" && i.value !== childLine).map((i) => noMd(i.value));
  const supplies = items.find((i) => i.key === "supplies")?.value;
  const mealItem = items.find((i) => i.key === "meal");
  const meal = mealItem ? splitMeal(mealItem.value) : null;
  const sentAt = note.sent_at ? new Date(note.sent_at).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false }) : "";

  /* 알림장에 담은 대표 사진: 확정된 것만, 식단 1장·활동 1장(role이 없으면 첫 장은 식단, 둘째 장은 활동) */
  const confirmed = (note.photos ?? []).filter((x) => !x.review_status || x.review_status === "confirmed");
  const hasRole = confirmed.some((x) => x.role);
  const mealNotePhoto = confirmed.find((x) => x.role === "meal") ?? (!hasRole && confirmed.length >= 2 ? confirmed[0] : undefined);
  const notePhoto = confirmed.find((x) => x.role === "activity") ?? (!hasRole ? (confirmed.length >= 2 ? confirmed[1] : confirmed[0]) : undefined);
  /* 이 기기에서 선생님이 확정한 대표 사진(서버 사진 칸이 생기기 전까지) */
  const [sel] = useNotePhotoSelection(user?.classroom_ids[0], date);
  const picks = useAiPhotoBatch(date).data;
  const localRep = sel.confirmed ? picks?.find((p) => p.id === sel.repId) : undefined;
  const activityUrl = notePhoto?.file_url ?? localRep?.url ?? tempPhoto?.file_url;
  const isTemp = !notePhoto && !localRep;

  return (
    <article aria-label="오늘 알림장" className="overflow-hidden rounded-[24px] bg-card shadow-card">
      <div className="p-5">
        <div className="flex items-center justify-between gap-2 text-caption text-ink2">
          <span className="font-bold text-accent-ink">오늘 알림장</span>
          <span className="flex items-center gap-2">
            {note.corrected_at && <b className="text-lav">정정</b>}
            {sentAt && <time className="tabular-nums">{sentAt}</time>}
          </span>
        </div>
        <h2 className="mt-1.5 text-headline font-bold leading-snug">{sentCount}가정에 알림장을 보냈어요</h2>

        {/* 준비물이 맨 위 */}
        {supplies && (
          <div className="mt-4 rounded-xl bg-tint px-3.5 py-3">
            <p className="font-display text-footnote font-bold text-accent-ink">준비물</p>
            <p className="mt-0.5 text-callout leading-relaxed">{noMd(supplies)}</p>
          </div>
        )}

        {/* 오늘의 이야기와 식단: 각각 사진 아래에 글 */}
        <div className={`mt-3 grid gap-2.5 ${meal ? "grid-cols-2" : "grid-cols-1"}`}>
          <section aria-label="오늘의 이야기" className="overflow-hidden rounded-xl bg-g">
            <div className="relative">
              {activityUrl ? (
                <NotePhotoImg url={activityUrl} alt={notePhoto?.alt || "오늘 활동 대표 사진"} className="aspect-[4/3] w-full overflow-hidden" />
              ) : (
                <div className="grid aspect-[4/3] w-full place-items-center bg-tint px-3 text-center">
                  <span className="grid justify-items-center gap-1 text-ink2"><Icon name="photo" className="size-6" /><span className="text-caption leading-snug">활동 대표 사진은 연결되면 여기에 나와요</span></span>
                </div>
              )}
              <span className="absolute left-2 top-2 rounded-full bg-ink/75 px-2.5 py-1 text-caption font-bold text-card">{isTemp ? "활동 임시 사진" : "활동 사진"}</span>
            </div>
            <div className="px-3 py-2.5">
              <p className="font-display text-footnote font-bold text-accent-ink">오늘의 이야기</p>
              {story.length > 0 ? story.map((t, k) => <p key={k} className="mt-0.5 text-callout leading-snug">{t}</p>) : <p className="mt-0.5 text-callout text-ink2">알림장에 적은 반 활동이 없어요</p>}
            </div>
          </section>

          {meal && (
            <section aria-label="식단" className="overflow-hidden rounded-xl bg-g">
              <div className="relative">
                {mealNotePhoto ? (
                  <AuthPhoto photo={mealNotePhoto} alt={mealNotePhoto.alt || "오늘 식단 사진"} className="aspect-[4/3] w-full overflow-hidden" />
                ) : mealPhoto && mealSrc ? (
                  <img src={mealSrc} alt={`${mealPhoto.main_dish} 식단 참고 사진`} className="aspect-[4/3] w-full object-cover" />
                ) : (
                  <div className="grid aspect-[4/3] w-full place-items-center bg-ok-tint text-ok"><Icon name="class" className="size-7" /></div>
                )}
                <span className="absolute left-2 top-2 rounded-full bg-ink/75 px-2.5 py-1 text-caption font-bold text-card">{mealNotePhoto ? "식단 사진" : "식단 참고 사진"}</span>
              </div>
              <div className="px-3 py-2.5">
                <p className="font-display text-footnote font-bold text-accent-ink">식단</p>
                <div className="mt-0.5 grid gap-1 text-callout font-semibold leading-snug">
                  {meal.lunch && <p><span className="mr-1.5 text-ink2">점심</span>{meal.lunch}</p>}
                  {meal.snack && <p><span className="mr-1.5 text-ink2">간식</span>{meal.snack}</p>}
                </div>
              </div>
            </section>
          )}
        </div>

        <SubButton className="mt-4 w-full rounded-lg" onClick={() => nav("/teacher/notes?tab=notes")}>보낸 알림장 보기</SubButton>
      </div>
    </article>
  );
}
