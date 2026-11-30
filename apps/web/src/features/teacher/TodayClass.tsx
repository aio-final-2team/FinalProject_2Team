import { Link } from "react-router";
import { usePhotoUrl, usePosts } from "@/api/feed";
import { useNextMeal } from "@/api/meals";
import { useMealPhoto } from "@/api/mealPhotos";
import { useNotes } from "@/api/notes";
import { useSession } from "@/app/session";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Icon } from "@/components/Icon";
import { noMd, todayKST } from "@/domain/notes";

/** 알림장 식사 줄 "점심: … / 오후 간식: …"을 점심·오후 간식으로 나눈다 */
const splitMeal = (value: string) => {
  const [lunch, snack] = noMd(value).split(/\s*\/\s*(?=오후\s*간식)/);
  return { lunch: (lunch ?? "").replace(/^점심\s*[:：]\s*/, "").trim(), snack: (snack ?? "").replace(/^오후\s*간식\s*[:：]\s*/, "").trim() };
};

/**
 * 홈 '오늘 우리 반': 오늘 알림장에 담긴 급식과 반 활동을 작은 카드로 보인다.
 * 알림장이 아직 없으면 급식은 식단표에서, 반 활동은 오늘 올라온 소식에서 가져온다.
 */
export function TodayClass() {
  const { user } = useSession();
  const date = todayKST();
  const docMeal = useNextMeal(date).data;
  const mealPhoto = useMealPhoto(docMeal?.date).data;
  const mealSrc = usePhotoUrl(mealPhoto?.file_url ?? "").data;
  const mealImg = mealPhoto && mealSrc ? { fileUrl: mealSrc, mainDish: mealPhoto.main_dish } : null;

  /* 알림장 기준: 보낸 알림장을 먼저, 없으면 오늘 알림장 중 첫 번째. 급식·반 활동 줄은 아이마다 같다 */
  const notes = useNotes(user?.classroom_ids[0], date).data;
  const note = notes?.find((n) => n.status === "sent") ?? notes?.[0];
  const mealItem = note?.content.items.find((i) => i.key === "meal");
  const noteMeal = mealItem ? splitMeal(mealItem.value) : null;
  const childLine = note?.content.items.find((i) => i.key === "child")?.value;
  const noteActivity = note?.content.items.filter((i) => i.key === "day" && i.value !== childLine).map((i) => noMd(i.value)).join(" ");

  /* 알림장 대표 사진: 확정된 사진만, 식단 1장·활동 1장 */
  const confirmed = (note?.photos ?? []).filter((x) => !x.review_status || x.review_status === "confirmed");
  const noteMealPhoto = confirmed.find((x) => x.role === "meal") ?? (confirmed.length >= 2 && !confirmed.some((x) => x.role) ? confirmed[0] : undefined);
  const noteActivityPhoto = confirmed.find((x) => x.role === "activity") ?? (!confirmed.some((x) => x.role) ? (confirmed.length >= 2 ? confirmed[1] : confirmed[0]) : undefined);

  const posts = usePosts(user ? { kind: "org", id: user.org_id } : undefined).data;
  /* 알림장에 반 활동이 없을 때만 오늘 올라온 소식을 쓴다. 지난 글은 날짜 없이 보이면 오늘 일처럼 읽혀서 쓰지 않는다 */
  const post = noteActivity ? undefined : (posts ?? []).filter((p) => p.status === "published" && p.created_at.slice(0, 10) === date).sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const activity = noteActivity || post?.body;
  const photo = noteActivityPhoto ?? post?.photos[0];

  const lunch = noteMeal?.lunch || docMeal?.lunch;
  const snack = noteMeal ? noteMeal.snack : docMeal?.snack;

  return (
    <>
      <Link to="/teacher/class" aria-label="급식" className={`flex flex-col gap-2.5 rounded-[24px] bg-card p-3 shadow-card transition-transform duration-100 active:scale-[.98] ${activity ? "" : "col-span-2"}`}>
        {noteMealPhoto ? (
          <AuthPhoto photo={noteMealPhoto} alt={noteMealPhoto.alt || "오늘 급식 사진"} className={`w-full overflow-hidden rounded-[18px] ${activity ? "aspect-[4/3]" : "aspect-[16/9]"}`} />
        ) : mealImg ? (
          <img src={mealImg.fileUrl} alt={`${mealImg.mainDish} 급식 참고 사진`} className={`w-full rounded-[18px] object-cover ${activity ? "aspect-[4/3]" : "aspect-[16/9]"}`} />
        ) : (
          <span className="grid aspect-[4/3] w-full place-items-center rounded-[18px] bg-ok-tint text-ok"><Icon name="class" className="size-8" /></span>
        )}
        <span className="block px-0.5">
          <b className="text-footnote text-accent-ink">급식</b>
          {lunch || snack ? (
            <dl className="mt-1 grid gap-1 text-callout font-semibold leading-snug">
              {lunch && <div className="flex gap-2"><dt className="w-9 shrink-0 text-ink2">점심</dt><dd className="line-clamp-3 min-w-0">{lunch}</dd></div>}
              {snack && <div className="flex gap-2"><dt className="w-9 shrink-0 text-ink2">간식</dt><dd className="line-clamp-2 min-w-0">{snack}</dd></div>}
            </dl>
          ) : (
            <span className="mt-0.5 block text-callout font-semibold">등록된 식단이 없어요</span>
          )}
        </span>
      </Link>

      {activity && (
        <Link to={noteActivity ? "/teacher/notes" : "/teacher/feed"} aria-label="반 활동" className="flex flex-col gap-2.5 rounded-[24px] bg-lav-tint p-4 transition-transform duration-100 active:scale-[.98]">
          {photo ? (
            <AuthPhoto photo={photo} className="aspect-[4/3] w-full overflow-hidden rounded-[18px]" />
          ) : (
            <span className="grid size-11 place-items-center rounded-2xl bg-card text-lav shadow-card"><Icon name="class" className="size-5" /></span>
          )}
          <span className="block">
            <b className="text-footnote text-lav">반 활동</b>
            <span className="mt-0.5 line-clamp-4 block text-callout font-semibold leading-snug">{activity}</span>
          </span>
        </Link>
      )}
    </>
  );
}
