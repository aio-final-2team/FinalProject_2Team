import { useEffect, useState } from "react";
import { Link } from "react-router";
import { useClassPhotos } from "@/api/classPhotos";
import { PhotoProcessing } from "@/components/PhotoProcessing";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Icon } from "@/components/Icon";
import { Sheet } from "@/components/Sheet";
import { FaceSheet } from "./FaceSheet";
import { QueryErrorInline } from "./QueryErrorInline";
import { Pill, StepCard } from "./ui";
import { useConfirmedCover } from "./useConfirmedCover";

const MAX_SUGGEST = 10;

/** 오늘 모인 사진: 정리된 사진은 활동 찾기에 자동 사용하고 교사는 대표 1장만 고른다. */
export function PhotosCard({ cid, date, picked, onPick, cover, onCover, families, hideHead = false }: { cid: string; date: string; picked: string[]; onPick: (ids: string[]) => void; cover?: string | null; onCover?: (id: string | null) => void; families?: number; hideHead?: boolean }) {
  const { day } = useClassPhotos(cid, date);
  const [faces, setFaces] = useState(false);
  const [view, setView] = useState<string | null>(null);
  const items = (day.data?.items ?? []).filter((p) => p.status !== "removed");
  const usable = items.filter((p) => p.status === "ready" || p.status === "published");
  const review = day.data?.review ?? [];
  const reviewPhotos = new Set(review.map(r => r.photo_id));
  const confirmedCover = useConfirmedCover(cover, day.data?.review, onCover);
  const processing = items.filter((p) => p.status === "processing").length;

  /* 활동 찾기는 정리가 끝난 사진 최대 10장을 자동으로 쓴다. */
  const auto = usable.slice(0, MAX_SUGGEST).map((p) => p.id);
  useEffect(() => {
    if (auto.join() !== picked.join()) onPick(auto);
  }, [auto.join()]); // eslint-disable-line react-hooks/exhaustive-deps
  const viewing = items.find((p) => p.id === view);
  /* 12/08: 사진은 활동 사진 한 곳에서만 올린다. 알림장에는 다녀오는 링크만(쓰던 글·대표 사진은 이 기기에 남는다) */
  const more = (
    <Link to="/teacher/photos?return=notes" className="-my-1 inline-flex min-h-11 items-center gap-1 text-footnote font-semibold text-accent-ink active:opacity-70">
      <Icon name="photo" className="size-4" />활동 사진에 사진 더 넣기 ›
    </Link>
  );

  return (
    <StepCard id="step-photos" hideHead={hideHead && items.length > 0} title={items.length ? "오늘 모인 사진" : "오늘 사진"} sub={items.length ? (onCover ? `대표 사진 1장을 눌러 골라요. 정리된 사진은 활동 찾기에 자동으로 써요. 대표 사진은 ${families ? `${families}가정 ` : "모든 가정 "}알림장 맨 위에 같이 가요.` : "하루 동안 올린 사진이에요. 다시 올리지 않아도 돼요.") : undefined}>
      {day.isError ? (
        <QueryErrorInline onRetry={() => void day.refetch()} text="사진을 불러오지 못했어요. 사진 없이 직접 적어도 돼요." />
      ) : items.length === 0 && !day.isLoading ? (
        <div className="grid justify-items-center gap-0.5 rounded-2xl bg-page px-4 py-5 text-center">
          <Icon name="photo" className="mb-1 size-6 text-ink2" />
          <b className="text-callout">오늘 올린 사진이 없어요</b>
          <span className="text-footnote text-ink2">사진 없이 아래 반 활동 한 줄로 써도 돼요.</span>
          <div className="mt-1">{more}</div>
        </div>
      ) : (
        <>
          <ul className="grid grid-cols-3 gap-1.5" aria-label="오늘 올린 사진">
            {items.map((p) => {
              /* 대표 사진은 정리가 끝났고 확인할 얼굴이 없는 사진만(12/04 성주: 오늘 모인 사진에서 맨 처음 고른다) */
              /* 확인할 얼굴이 남은 사진은 대표 후보에서 뺀다, 칩으로 그 자리에서 확인하고 돌아온다(12/21 성주) */
              const coverOk = (p.status === "ready" || p.status === "published") && !reviewPhotos.has(p.id);
              const isCover = confirmedCover === p.id;
              return (
                <li key={p.id} className="relative">
                  <button
                    type="button"
                    onClick={() => (onCover && coverOk ? onCover(isCover ? null : p.id) : setView(p.id))}
                    aria-pressed={onCover && coverOk ? isCover : undefined}
                    aria-label={onCover && coverOk ? (isCover ? "대표 사진, 누르면 뺍니다" : "대표 사진으로 고르기") : `${p.status === "processing" ? "정리 중인 사진" : p.status === "failed" ? "정리하지 못한 사진" : p.status === "blurry" ? "흐린 사진" : "사진"} 크게 보기`}
                    className={`relative block aspect-square w-full overflow-hidden rounded-xl transition-[transform,box-shadow] duration-200 active:scale-[.97] ${isCover ? "ring-[3px] ring-inset ring-accent" : ""}`}
                  >
                    <AuthPhoto photo={p} alt="" className={`size-full ${p.status === "blurry" || p.status === "failed" ? "grayscale" : ""}`}>
                      {p.status === "processing" && <PhotoProcessing />}
                    </AuthPhoto>
                    {/* 대표로 고르는 순간 '대표' 표시가 튀어 오른다(나타날 때만, 기초규칙 5장) */}
                    {isCover && <span className="absolute left-1 top-1 rounded-[6px] bg-accent px-1.5 text-caption font-bold text-on-accent">대표</span>}
                    {p.status === "blurry" && <span className="absolute bottom-1 left-1 rounded-full bg-ink/75 px-1.5 py-0.5 text-caption font-bold text-card">흐림</span>}
                    {p.status === "failed" && <span className="absolute bottom-1 left-1 rounded-full bg-ink/75 px-1.5 py-0.5 text-caption font-bold text-card">정리 못함</span>}
                  </button>
                </li>
              );
            })}
          </ul>
          {/* 상태는 색 글자만, 할 수 있는 일은 파란 글자 버튼(높이 44)으로 한 줄에(12/07 통일) */}
          <div className="mt-1.5 flex flex-wrap items-center gap-x-4">
            {processing > 0 && <Pill>정리 중 {processing}장</Pill>}
            {review.length > 0 && <Pill tone="warn" onClick={() => setFaces(true)}>확인할 얼굴 {review.length} ›</Pill>}
            {more}
          </div>
        </>
      )}
      <FaceSheet cid={cid} date={date} open={faces} onClose={() => setFaces(false)} />
      <Sheet open={!!viewing} onClose={() => setView(null)} title="사진 크게 보기">
        {viewing && (
          <>
            <AuthPhoto photo={viewing} alt="오늘 올린 사진" fit="contain" className="max-h-[52dvh] w-full rounded-2xl bg-g" />
            <p className="text-footnote text-ink2">
              {viewing.status === "failed" ? "정리하지 못한 사진이에요. 활동 사진에서 다시 올려 주세요." : viewing.status === "processing" ? "아이별로 정리하고 있어요." : viewing.status === "blurry" ? "흐린 사진이라 활동 찾기와 대표 사진에서 뺐어요." : "정리된 사진이라 활동 찾기에 자동으로 써요."}
            </p>
          </>
        )}
      </Sheet>
    </StepCard>
  );
}
