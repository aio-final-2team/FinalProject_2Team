import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { useClassPhotos } from "@/api/classPhotos";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Icon } from "@/components/Icon";
import { QueryErrorInline } from "./QueryErrorInline";
import { FaceSheet } from "./FaceSheet";
import { Pill, StepCard } from "./ui";

const MAX_FILES = 20;
const MAX_SUGGEST = 10;
const TYPES = ["image/jpeg", "image/png", "image/webp"];

/** 1단계 오늘 사진: 올리기 → 정리 상태 → 활동 찾기에 쓸 사진 고르기 → 확인할 얼굴(시트) */
export function PhotosCard({ cid, date, picked, onPick }: { cid: string; date: string; picked: string[]; onPick: (ids: string[]) => void }) {
  const { day, upload } = useClassPhotos(cid, date);
  const [msg, setMsg] = useState("");
  const [sheet, setSheet] = useState(false);
  const touched = useRef(false);
  const items = (day.data?.items ?? []).filter((p) => p.status !== "removed");
  const usable = items.filter((p) => p.status === "ready" || p.status === "published");
  const processing = items.filter((p) => p.status === "processing").length;
  const blurry = items.filter((p) => p.status === "blurry").length;
  const review = day.data?.review ?? [];
  const reviewPhotos = new Set(review.map((r) => r.photo_id));

  /* 처음 정리가 끝나면 쓸 수 있는 사진을 10장까지 미리 골라 둔다. 선생님이 한 번이라도 고치면 그대로 둔다 */
  useEffect(() => {
    if (touched.current) return;
    const ids = usable.slice(0, MAX_SUGGEST).map((p) => p.id);
    if (ids.length && ids.join() !== picked.join()) onPick(ids);
  }, [usable.map((p) => p.id).join()]); // eslint-disable-line react-hooks/exhaustive-deps

  const toggle = (id: string) => {
    touched.current = true;
    onPick(picked.includes(id) ? picked.filter((x) => x !== id) : picked.length >= MAX_SUGGEST ? picked : [...picked, id]);
  };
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
    <StepCard id="step-photos" title="오늘 사진" tag="권장" sub="사진을 올리면 AI가 아이별로 정리해요.">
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
          <div className="grid grid-cols-3 gap-1.5" role="group" aria-label="활동 찾기에 쓸 사진 고르기">
            {items.map((p) => {
              const on = picked.includes(p.id);
              const can = p.status === "ready" || p.status === "published";
              return (
                <button
                  key={p.id}
                  type="button"
                  disabled={!can}
                  aria-pressed={can ? on : undefined}
                  aria-label={p.status === "processing" ? "정리 중인 사진" : p.status === "blurry" ? "흐린 사진" : on ? "활동 찾기에 쓰는 사진, 누르면 뺍니다" : "활동 찾기에 쓸 사진으로 고르기"}
                  onClick={() => toggle(p.id)}
                  className={`relative aspect-square overflow-hidden rounded-xl ${on ? "ring-[3px] ring-accent ring-inset" : ""} ${reviewPhotos.has(p.id) ? "outline outline-2 -outline-offset-2 outline-lav" : ""}`}
                >
                  <AuthPhoto photo={p} alt="" className={`size-full ${p.status === "blurry" ? "grayscale" : ""}`} />
                  {p.status === "processing" && <span className="absolute inset-0 grid place-items-center bg-ink/45 text-caption font-bold text-card">정리 중</span>}
                  {p.status === "blurry" && <span className="absolute bottom-1 left-1 rounded-full bg-ink/75 px-1.5 py-0.5 text-caption font-bold text-card">흐림</span>}
                  {on && (
                    <span aria-hidden className="absolute right-1 top-1 grid size-5 place-items-center rounded-full bg-accent text-on-accent">
                      <Icon name="check" className="size-3" />
                    </span>
                  )}
                </button>
              );
            })}
            {upload.isPending && <div aria-busy className="skel aspect-square rounded-xl" />}
          </div>
          <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
            {usable.length > 0 && <Pill tone="ok">정리 끝 · {usable.length}장</Pill>}
            {processing > 0 && <Pill>정리 중 {processing}장</Pill>}
            {blurry > 0 && <Pill>흐린 사진 {blurry}장</Pill>}
            {review.length > 0 && <Pill tone="warn" onClick={() => setSheet(true)}>확인할 얼굴 {review.length} ›</Pill>}
          </div>
          <p className="mt-2 text-caption text-ink2">눌러서 활동 찾기에 쓸 사진을 골라요 ({picked.length}/{MAX_SUGGEST}장).</p>
          <div className="mt-1 flex items-center justify-between">
            <label className="inline-flex h-9 cursor-pointer items-center text-footnote font-semibold text-accent-ink">
              사진 더 올리기
              {input}
            </label>
            <Link to="/teacher/photos" className="inline-flex h-9 items-center text-footnote font-semibold text-accent-ink">
              가정에 공개하기 ›
            </Link>
          </div>
        </>
      )}
      {msg && (
        <p role="alert" className="mt-2 text-footnote font-medium text-danger">
          {msg}
        </p>
      )}
      <FaceSheet cid={cid} date={date} open={sheet} onClose={() => setSheet(false)} />
    </StepCard>
  );
}
