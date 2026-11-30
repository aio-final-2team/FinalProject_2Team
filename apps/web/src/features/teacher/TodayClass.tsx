import { Link } from "react-router";
import { useDocument, useDocuments } from "@/api/documents";
import { usePhotoUrl, usePosts } from "@/api/feed";
import { pickNotice, plain, useNextMeal } from "@/api/meals";
import { useMealPhoto } from "@/api/mealPhotos";
import { useNotes } from "@/api/notes";
import { useSession } from "@/app/session";
import { AuthPhoto } from "@/components/AuthPhoto";
import { noMd, todayKST } from "@/domain/notes";

/** 통신문 본문 조각의 앞 두 줄을 한 줄로 잇는다(제목·표 줄은 건너뛰고 목록 기호는 뗀다) */
const firstLine = (text?: string) =>
  (text ?? "")
    .split("\n")
    .map((l) => plain(l.replace(/^\s*[-*]\s+/, "")))
    .filter((l) => l && !l.startsWith("#") && !l.startsWith("|"))
    .slice(0, 2)
    .join(" · ")
    .slice(0, 90);

/** 보낸 알림장의 식사 줄 "점심: … / 오후 간식: …"을 점심·오후 간식으로 나눈다 */
const splitMeal = (value: string) => {
  const [lunch, snack] = noMd(value).split(/\s*\/\s*(?=오후\s*간식)/);
  return { lunch: (lunch ?? "").replace(/^점심\s*[:：]\s*/, "").trim(), snack: (snack ?? "").replace(/^오후\s*간식\s*[:：]\s*/, "").trim() };
};

/**
 * 홈 '오늘 우리 반': 급식·가정통신문 한 건·반 활동과 각 이미지.
 * 알림장을 보낸 뒤에는 최종으로 보낸 알림장의 식사·반 활동 줄을 보여 준다. 보내기 전에는 식단표와 오늘 올라온 소식을 쓴다.
 */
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

  /* 보낸 알림장(반 공통 줄은 아이마다 같다): 식사 줄과 반 활동 줄 */
  const sent = useNotes(user?.classroom_ids[0], date).data?.find((n) => n.status === "sent");
  const sentMealItem = sent?.content.items.find((i) => i.key === "meal");
  const sentMeal = sentMealItem ? splitMeal(sentMealItem.value) : null;
  const childLine = sent?.content.items.find((i) => i.key === "child")?.value;
  const sentActivity = sent?.content.items.filter((i) => i.key === "day" && i.value !== childLine).map((i) => noMd(i.value)).join(" ");
  const lunch = sentMeal?.lunch || meal?.lunch;
  const snack = sentMeal ? sentMeal.snack : meal?.snack;
  const activity = sentActivity || latest?.body;

  return (
    <section aria-label="오늘 우리 반" className="mt-4">
      <h2 className="mb-2 px-1 text-footnote font-semibold text-ink2">오늘 우리 반</h2>
      <div className="rounded-xl bg-tint p-4 shadow-card">
        <dl className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-x-3 gap-y-2.5 text-callout">
          <dt className="pt-px text-footnote font-bold text-accent-ink">급식</dt>
          <dd>
            <Link to="/teacher/class" className="block active:opacity-70">
              {lunch ? `점심 ${lunch}` : "등록된 식단이 없어요"}
              {snack && <span className="block text-footnote text-ink2">오후 간식 {snack}</span>}
            </Link>
          </dd>
          <dt className="pt-px text-footnote font-bold text-accent-ink">가정통신문</dt>
          <dd>
            <Link to={notice ? `/teacher/class/${notice.id}` : "/teacher/class"} className="block active:opacity-70">
              <span className="block truncate">{notice ? notice.title : "등록된 가정통신문이 없어요"}</span>
              {line && <span className="line-clamp-1 text-footnote text-ink2">{line}</span>}
            </Link>
          </dd>
          {activity && (
            <>
              <dt className="pt-px text-footnote font-bold text-accent-ink">반 활동</dt>
              <dd>
                <Link to={sentActivity ? "/teacher/notes" : "/teacher/feed"} className="line-clamp-2 block active:opacity-70">{activity}</Link>
              </dd>
            </>
          )}
        </dl>
        {(mealImg || photo) && (
          <div className={`mt-3 grid gap-2 ${mealImg && photo ? "grid-cols-2" : "grid-cols-1"}`}>
            {mealImg ? <Link to="/teacher/class" className="block overflow-hidden rounded-lg active:opacity-80"><img src={mealImg.fileUrl} alt={`${mealImg.mainDish} 급식 참고 사진`} className="aspect-[4/3] w-full object-cover" /></Link> : null}
            {photo ? <Link to="/teacher/feed" className="block overflow-hidden rounded-lg active:opacity-80"><AuthPhoto photo={photo} className="aspect-[4/3] w-full" /></Link> : null}
          </div>
        )}
      </div>
    </section>
  );
}
