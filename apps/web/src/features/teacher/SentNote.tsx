import { useNavigate } from "react-router";
import { usePhotoUrl } from "@/api/feed";
import { useNextMeal } from "@/api/meals";
import { useMealPhoto } from "@/api/mealPhotos";
import { useNotes } from "@/api/notes";
import { useSession } from "@/app/session";
import { AuthPhoto } from "@/components/AuthPhoto";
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
  const activityPhoto = confirmed.find((x) => x.role === "activity") ?? (!hasRole ? (confirmed.length >= 2 ? confirmed[1] : confirmed[0]) : undefined);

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

        <div className="mt-4 rounded-xl bg-g p-3.5">
          <p className="mb-2 text-footnote font-semibold text-ink2">오늘의 이야기</p>
          {activityPhoto ? (
            <AuthPhoto photo={activityPhoto} alt={activityPhoto.alt || "오늘 활동 대표 사진"} className="mb-2.5 aspect-[16/9] w-full overflow-hidden rounded-lg" />
          ) : (
            <div className="mb-2.5 grid aspect-[16/9] w-full place-items-center rounded-lg border border-dashed border-line bg-card px-4 text-center">
              <span className="grid justify-items-center gap-1 text-ink2"><Icon name="photo" className="size-6" /><span className="text-footnote leading-snug">오늘 활동 대표 사진은 연결되면 여기에 나와요</span></span>
            </div>
          )}
          {story.length > 0 ? story.map((t, k) => <p key={k} className="mt-1 text-callout leading-relaxed">{t}</p>) : <p className="text-callout text-ink2">알림장에 적은 반 활동이 없어요</p>}
        </div>

        <dl className="mt-3 grid gap-2 text-callout sm:grid-cols-2">
          {supplies && (
            <div className="rounded-xl bg-tint px-3.5 py-3">
              <dt className="font-display text-footnote font-bold text-accent-ink">준비물</dt>
              <dd className="mt-0.5 leading-relaxed">{noMd(supplies)}</dd>
            </div>
          )}
          {meal && (
            <div className="rounded-xl bg-tint px-3.5 py-3">
              <dt className="font-display text-footnote font-bold text-accent-ink">식사</dt>
              <dd className="mt-0.5 grid gap-1 font-semibold leading-snug">
                {meal.lunch && <span className="flex gap-2"><span className="w-9 shrink-0 text-ink2">점심</span><span className="min-w-0">{meal.lunch}</span></span>}
                {meal.snack && <span className="flex gap-2"><span className="w-9 shrink-0 text-ink2">간식</span><span className="min-w-0">{meal.snack}</span></span>}
              </dd>
              {mealNotePhoto ? (
                <AuthPhoto photo={mealNotePhoto} alt={mealNotePhoto.alt || "오늘 급식 사진"} className="mt-2 aspect-[16/9] w-full overflow-hidden rounded-lg" />
              ) : mealPhoto && mealSrc ? (
                <img src={mealSrc} alt={`${mealPhoto.main_dish} 급식 참고 사진`} className="mt-2 aspect-[16/9] w-full rounded-lg object-cover" />
              ) : null}
            </div>
          )}
        </dl>

        <SubButton className="mt-4 w-full rounded-lg" onClick={() => nav("/teacher/notes?tab=notes")}>보낸 알림장 보기</SubButton>
      </div>
    </article>
  );
}
