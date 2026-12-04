import { useEffect, useState } from "react";
import { useClassPhotos } from "@/api/classPhotos";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Icon } from "@/components/Icon";
import { Sheet } from "@/components/Sheet";
import { SubButton } from "@/components/Dock";
import { QueryErrorInline } from "./QueryErrorInline";
import { FaceSheet } from "./FaceSheet";
import { Pill, StepCard } from "./ui";
import { AiLine } from "@/components/AiNote";

const MAX_FILES = 20;
const MAX_SUGGEST = 10;
const TYPES = ["image/jpeg", "image/png", "image/webp"];

/** 1단계 오늘 사진: 올리기 → 정리 상태 → 활동 찾기에 쓸 사진 고르기 → 확인할 얼굴(시트) */
export function PhotosCard({ cid, date, picked, onPick }: { cid: string; date: string; picked: string[]; onPick: (ids: string[]) => void }) {
  const { day, upload } = useClassPhotos(cid, date);
  const [msg, setMsg] = useState("");
  const [sheet, setSheet] = useState(false);
  const [view, setView] = useState<string | null>(null);
  const [excluded, setExcluded] = useState<string[]>([]);
  const items = (day.data?.items ?? []).filter((p) => p.status !== "removed");
  const usable = items.filter((p) => p.status === "ready" || p.status === "published");
  const processing = items.filter((p) => p.status === "processing").length;
  const blurry = items.filter((p) => p.status === "blurry").length;
  const review = day.data?.review ?? [];
  const reviewPhotos = new Set(review.map((r) => r.photo_id));
  /* 사진 정리가 아이별로 나눈 결과(서버 children). 분류된 아이 수만 말한다 */
  const sorted = (day.data?.children ?? []).filter((c) => c.photo_ids.length).length;

  /* 활동 찾기는 정리가 끝난 사진으로 자동으로 한다(최대 10장). 선생님은 뺄 사진만 크게 보기에서 고른다 */
  const auto = usable.filter((p) => !excluded.includes(p.id)).slice(0, MAX_SUGGEST).map((p) => p.id);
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
    <StepCard id="step-photos" title={items.length ? "오늘 모인 사진" : "오늘 사진"} tag="권장" sub={items.length ? "하루 동안 올린 사진이에요. 다시 올리지 않아도 돼요." : "오늘 올린 사진이 없어요. 여기서 올리거나, 사진 없이 활동을 적어도 돼요."}>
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
              const out = excluded.includes(p.id);
              return (
                <li key={p.id}>
                  <button
                    type="button"
                    onClick={() => setView(p.id)}
                    aria-label={`${p.status === "processing" ? "정리 중인 사진" : p.status === "blurry" ? "흐린 사진" : out ? "활동 찾기에서 뺀 사진" : "사진"} 크게 보기`}
                    className={`relative block aspect-square w-full overflow-hidden rounded-xl active:opacity-90 ${reviewPhotos.has(p.id) ? "outline outline-2 -outline-offset-2 outline-lav" : ""}`}
                  >
                    <AuthPhoto photo={p} alt="" className={`size-full ${p.status === "blurry" || out ? "grayscale" : ""} ${out ? "opacity-50" : ""}`} />
                    {p.status === "processing" && <span className="absolute inset-0 grid place-items-center bg-ink/45 text-caption font-bold text-card">정리 중</span>}
                    {(p.status === "blurry" || out) && <span className="absolute bottom-1 left-1 rounded-full bg-ink/75 px-1.5 py-0.5 text-caption font-bold text-card">{out ? "뺐어요" : "흐림"}</span>}
                  </button>
                </li>
              );
            })}
            {upload.isPending && <li aria-busy className="skel aspect-square rounded-xl" />}
          </ul>
          {sorted > 0 && (
            <AiLine who="사진 정리" to="선생님" className="mt-2.5">사진 속 아이 {sorted}명을 분류했어요.{review.length ? " 선생님이 확인해 주세요." : ""}</AiLine>
          )}
          <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
            {usable.length > 0 && <Pill tone="ok">정리 끝 · {usable.length}장</Pill>}
            {processing > 0 && <Pill>정리 중 {processing}장</Pill>}
            {blurry > 0 && <Pill>흐린 사진 {blurry}장</Pill>}
            {review.length > 0 && <Pill tone="warn" onClick={() => setSheet(true)}>확인할 얼굴 {review.length} ›</Pill>}
          </div>
          {usable.length > 0 && <p className="mt-2 text-caption text-ink2">정리된 사진 {picked.length}장으로 활동을 찾아요.{usable.length > MAX_SUGGEST ? " 한 번에 10장까지 써요." : ""} 사진을 누르면 크게 보여요.</p>}
          <div className="mt-1 flex items-center justify-between">
            <label className="inline-flex h-9 cursor-pointer items-center text-footnote font-semibold text-accent-ink">
              사진 더 올리기
              {input}
            </label>
          </div>
        </>
      )}
      {msg && (
        <p role="alert" className="mt-2 text-footnote font-medium text-danger">
          {msg}
        </p>
      )}
      <FaceSheet cid={cid} date={date} open={sheet} onClose={() => setSheet(false)} />
      <Sheet open={!!viewing} onClose={() => setView(null)} title="사진 크게 보기">
        {viewing && (
          <>
            <AuthPhoto photo={viewing} alt="오늘 올린 사진" fit="contain" className="max-h-[52dvh] w-full rounded-2xl bg-g" />
            <p className="text-footnote text-ink2">
              {viewing.status === "processing" ? "아이별로 정리하고 있어요." : viewing.status === "blurry" ? "흐린 사진이라 활동 찾기와 대표 사진에서 뺐어요." : reviewPhotos.has(viewing.id) ? "누구인지 확인할 얼굴이 있어요." : excluded.includes(viewing.id) ? "활동 찾기에서 뺀 사진이에요." : "활동 찾기에 쓰는 사진이에요."}
            </p>
            {reviewPhotos.has(viewing.id) && (
              <SubButton tone="tint" className="h-11 w-full" onClick={() => { setView(null); setSheet(true); }}>
                얼굴 확인하기
              </SubButton>
            )}
            {(viewing.status === "ready" || viewing.status === "published") && (
              <SubButton tone="gray" className="h-11 w-full" onClick={() => setExcluded((cur) => (cur.includes(viewing.id) ? cur.filter((x) => x !== viewing.id) : [...cur, viewing.id]))}>
                {excluded.includes(viewing.id) ? "활동 찾기에 다시 쓰기" : "활동 찾기에서 빼기"}
              </SubButton>
            )}
          </>
        )}
      </Sheet>
    </StepCard>
  );
}
