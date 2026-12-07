import { useEffect, useState } from "react";
import { useClassPhotos } from "@/api/classPhotos";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Icon } from "@/components/Icon";
import { Sheet } from "@/components/Sheet";
import { QueryErrorInline } from "./QueryErrorInline";
import { AddPhotoTile, Pill, StepCard } from "./ui";
import { AiLine } from "@/components/AiNote";

const MAX_FILES = 20;
const MAX_SUGGEST = 10;
const TYPES = ["image/jpeg", "image/png", "image/webp"];

/** 오늘 모인 사진: 정리된 사진은 활동 찾기에 자동 사용하고 교사는 대표 1장만 고른다. */
export function PhotosCard({ cid, date, picked, onPick, cover, onCover, families, hideHead = false }: { cid: string; date: string; picked: string[]; onPick: (ids: string[]) => void; cover?: string | null; onCover?: (id: string | null) => void; families?: number; hideHead?: boolean }) {
  const { day, upload } = useClassPhotos(cid, date);
  const [msg, setMsg] = useState("");
  const [view, setView] = useState<string | null>(null);
  const items = (day.data?.items ?? []).filter((p) => p.status !== "removed");
  const usable = items.filter((p) => p.status === "ready" || p.status === "published");
  const processing = items.filter((p) => p.status === "processing").length;
  const blurry = items.filter((p) => p.status === "blurry").length;

  /* 활동 찾기는 정리가 끝난 사진 최대 10장을 자동으로 쓴다. */
  const auto = usable.slice(0, MAX_SUGGEST).map((p) => p.id);
  useEffect(() => {
    if (auto.join() !== picked.join()) onPick(auto);
  }, [auto.join()]); // eslint-disable-line react-hooks/exhaustive-deps
  const viewing = items.find((p) => p.id === view);
  const choose = (files: File[]) => {
    if (!files.length) return;
    if (files.length > MAX_FILES || files.some((f) => f.size > 5 * 1024 * 1024 || !TYPES.includes(f.type))) {
      setMsg("JPEG·PNG·WebP 사진을 20장까지, 한 장에 5MB 이하로 골라 주세요.");
      return;
    }
    setMsg("");
    upload.mutate(files, { onError: (e) => setMsg(e instanceof Error ? e.message : "사진을 올리지 못했어요. 다시 시도해 주세요.") });
  };
  const input = (
    <input
      aria-label="사진 올리기"
      type="file"
      accept="image/jpeg,image/png,image/webp"
      multiple
      disabled={upload.isPending}
      className="sr-only"
      onChange={(e) => {
        const files = Array.from(e.target.files ?? []);
        e.target.value = "";
        choose(files);
      }}
    />
  );

  return (
    <StepCard id="step-photos" hideHead={hideHead && items.length > 0} title={items.length ? "오늘 모인 사진" : "오늘 사진"} sub={items.length ? (onCover ? `대표 사진 1장을 눌러 골라요. 정리된 사진은 활동 찾기에 자동으로 써요. 대표 사진은 ${families ? `${families}가정 ` : "모든 가정 "}알림장 맨 위에 같이 가요.` : "하루 동안 올린 사진이에요. 다시 올리지 않아도 돼요.") : "오늘 올린 사진이 없어요. 여기서 올리거나, 사진 없이 활동을 적어도 돼요."}>
      {day.isError ? (
        <QueryErrorInline onRetry={() => void day.refetch()} text="사진을 불러오지 못했어요. 사진 없이 직접 적어도 돼요." />
      ) : items.length === 0 && !day.isLoading ? (
        <label className="block cursor-pointer rounded-2xl border-2 border-dashed border-line bg-page px-4 py-5 text-center text-footnote text-ink2 active:scale-[.99]">
          <Icon name="photo" className="mx-auto mb-1 size-6 text-accent" />
          <b className="block text-callout text-ink">{upload.isPending ? "올리는 중이에요" : "사진 올리기 · 최대 20장"}</b>
          JPEG·PNG·WebP, 한 장에 5MB까지
          {input}
        </label>
      ) : (
        <>
          <ul className="grid grid-cols-3 gap-1.5" aria-label="오늘 올린 사진">
            {items.map((p) => {
              /* 대표 사진은 정리가 끝났고 확인할 얼굴이 없는 사진만(12/04 성주: 오늘 모인 사진에서 맨 처음 고른다) */
              /* 알림장은 얼굴을 쓰지 않는다(팀 계약). 대표는 정리가 끝난 사진이면 고를 수 있고, 흐린 사진만 뺀다(12/07 성주) */
              const coverOk = p.status === "ready" || p.status === "published";
              const isCover = cover === p.id;
              return (
                <li key={p.id} className="relative">
                  <button
                    type="button"
                    onClick={() => (onCover && coverOk ? onCover(isCover ? null : p.id) : setView(p.id))}
                    aria-pressed={onCover && coverOk ? isCover : undefined}
                    aria-label={onCover && coverOk ? (isCover ? "대표 사진, 누르면 뺍니다" : "대표 사진으로 고르기") : `${p.status === "processing" ? "정리 중인 사진" : p.status === "blurry" ? "흐린 사진" : "사진"} 크게 보기`}
                    className={`relative block aspect-square w-full overflow-hidden rounded-xl transition-[transform,box-shadow] duration-200 active:scale-[.97] ${isCover ? "ring-[3px] ring-inset ring-accent" : ""}`}
                  >
                    <AuthPhoto photo={p} alt="" className={`size-full ${p.status === "blurry" ? "grayscale" : ""}`} />
                    {/* 대표로 고르는 순간 '대표' 표시가 튀어 오른다(나타날 때만, 기초규칙 5장) */}
                    {isCover && <span className="m-pop-now absolute left-1 top-1 rounded-[6px] bg-accent px-1.5 text-caption font-bold text-on-accent">대표</span>}
                    {p.status === "processing" && <span className="absolute inset-0 grid place-items-center bg-ink/45 text-caption font-bold text-card">정리 중</span>}
                    {p.status === "blurry" && <span className="absolute bottom-1 left-1 rounded-full bg-ink/75 px-1.5 py-0.5 text-caption font-bold text-card">흐림</span>}
                  </button>
                </li>
              );
            })}
            {upload.isPending && <li aria-busy className="skel aspect-square rounded-xl" />}
            <AddPhotoTile input={input} busy={upload.isPending} />
          </ul>
          {/* 사진 정리 AI 줄 + 확인할 곳을 문장 바로 뒤에(12/07 성주) */}
          {/* 12/07 성주 2-가: 활동 사진에서 이미 걸러 준 결과를 알림장에 맞게(흐린 사진 수·정리된 사진 수는 서버 사진 상태 그대로) */}
          {usable.length > 0 && (
            <AiLine who="사진 정리 AI" className="mt-2.5">{blurry > 0 ? `흐린 사진 ${blurry}장은 빼고 ${usable.length}장을 쓸게요.` : `사진 ${usable.length}장을 쓸게요.`}</AiLine>
          )}
          {/* 상태는 색 글자만, 할 수 있는 일은 파란 글자 버튼(높이 44)으로 한 줄에(12/07 통일) */}
          {(processing > 0 || blurry > 0) && <div className="mt-1.5 flex flex-wrap items-center gap-x-4">
            {processing > 0 && <Pill>정리 중 {processing}장</Pill>}
            {blurry > 0 && <Pill>흐린 사진 {blurry}장</Pill>}
          </div>}
        </>
      )}
      {msg && (
        <p role="alert" className="mt-2 text-footnote font-medium text-danger">
          {msg}
        </p>
      )}
      <Sheet open={!!viewing} onClose={() => setView(null)} title="사진 크게 보기">
        {viewing && (
          <>
            <AuthPhoto photo={viewing} alt="오늘 올린 사진" fit="contain" className="max-h-[52dvh] w-full rounded-2xl bg-g" />
            <p className="text-footnote text-ink2">
              {viewing.status === "processing" ? "아이별로 정리하고 있어요." : viewing.status === "blurry" ? "흐린 사진이라 활동 찾기와 대표 사진에서 뺐어요." : "정리된 사진이라 활동 찾기에 자동으로 써요."}
            </p>
          </>
        )}
      </Sheet>
    </StepCard>
  );
}
