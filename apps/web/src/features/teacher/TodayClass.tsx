import { Link } from "react-router";
import { useDocument, useDocuments } from "@/api/documents";
import { usePhotoUrl, usePosts } from "@/api/feed";
import { pickNotice, plain, useNextMeal } from "@/api/meals";
import { useMealPhoto } from "@/api/mealPhotos";
import { useSession } from "@/app/session";
import { Icon } from "@/components/Icon";
import { AuthPhoto } from "@/components/AuthPhoto";
import { todayKST } from "@/domain/notes";

/** 통신문 본문 조각의 앞 두 줄을 한 줄로 잇는다(제목·표 줄은 건너뛰고 목록 기호는 뗀다) */
const firstLine = (text?: string) =>
  (text ?? "")
    .split("\n")
    .map((l) => plain(l.replace(/^\s*[-*]\s+/, "")))
    .filter((l) => l && !l.startsWith("#") && !l.startsWith("|"))
    .slice(0, 2)
    .join(" · ")
    .slice(0, 90);

/** 홈 '오늘 우리 반': 급식(오늘 또는 가장 가까운 날짜)·가정통신문 한 건·반 활동(가장 최근 소식)과 각 이미지 */
export function TodayClass() {
  const { user } = useSession();
  const date = todayKST();
  const meal = useNextMeal(date).data;
  const mealPhoto = useMealPhoto(meal?.date).data;
  const mealSrc = usePhotoUrl(mealPhoto?.file_url ?? "").data;
  const mealImg = mealPhoto && mealSrc ? { fileUrl: mealSrc, mainDish: mealPhoto.main_dish } : null;
  const docs = useDocuments();
  const notice = pickNotice(docs.data, date);
  const noticeBody = useDocument(notice?.id).data;
  const posts = usePosts(user ? { kind: "org", id: user.org_id } : undefined).data;
  /* 반 활동은 오늘 올라온 소식만 보인다. 지난 글을 날짜 없이 보이면 오늘 일처럼 읽힌다 */
  const latest = (posts ?? []).filter((p) => p.status === "published" && p.created_at.slice(0, 10) === date).sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const photo = latest?.photos[0];
  const line = firstLine(noticeBody?.chunks?.[0]?.content);

  /* 작은 카드 세 장: 급식(사진), 가정통신문, 반 활동. 홈의 벤토 칸 안에 그대로 들어간다 */
  return (
    <>
      <Link to="/teacher/class" aria-label="급식" className="flex flex-col gap-2.5 rounded-[24px] bg-card p-3 shadow-card transition-transform duration-100 active:scale-[.98]">
        {mealImg ? (
          <img src={mealImg.fileUrl} alt={`${mealImg.mainDish} 급식 참고 사진`} className="aspect-[4/3] w-full rounded-[18px] object-cover" />
        ) : (
          <span className="grid aspect-[4/3] w-full place-items-center rounded-[18px] bg-ok-tint text-ok"><Icon name="class" className="size-8" /></span>
        )}
        <span className="block px-0.5">
          <b className="text-footnote text-accent-ink">급식</b>
          <span className="mt-0.5 line-clamp-2 block text-callout font-semibold leading-snug">{meal ? meal.lunch : "등록된 식단이 없어요"}</span>
          {meal?.snack && <span className="mt-0.5 line-clamp-1 block text-footnote text-ink2">간식 {meal.snack}</span>}
        </span>
      </Link>

      <Link to={notice ? `/teacher/class/${notice.id}` : "/teacher/class"} aria-label="가정통신문" className="flex flex-col gap-2.5 rounded-[24px] bg-tint p-4 transition-transform duration-100 active:scale-[.98]">
        <span className="grid size-11 place-items-center rounded-2xl bg-card text-accent-ink shadow-card"><Icon name="document" className="size-5" /></span>
        <span className="block">
          <b className="text-footnote text-accent-ink">가정통신문</b>
          <span className="mt-0.5 line-clamp-2 block text-callout font-semibold leading-snug">{notice ? notice.title : "등록된 가정통신문이 없어요"}</span>
          {line && <span className="mt-1 line-clamp-3 block text-footnote leading-relaxed text-ink2">{line}</span>}
        </span>
      </Link>

      {latest && (
        <Link to="/teacher/feed" aria-label="반 활동" className="col-span-2 flex items-center gap-3 rounded-[24px] bg-lav-tint p-3 transition-transform duration-100 active:scale-[.98]">
          {photo && <AuthPhoto photo={photo} className="aspect-[4/3] w-24 shrink-0 overflow-hidden rounded-[18px]" />}
          <span className="min-w-0 flex-1 px-1">
            <b className="text-footnote text-lav">반 활동</b>
            <span className="mt-0.5 line-clamp-3 block text-callout font-semibold leading-snug">{latest.body}</span>
          </span>
        </Link>
      )}
    </>
  );
}
