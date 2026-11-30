import { useEffect, useMemo, useState } from "react";
import { useChildren } from "@/api/notes";
import { useMealPhoto } from "@/api/mealPhotos";
import { AuthPhoto } from "@/components/AuthPhoto";
import { ChildAvatar } from "@/components/ChildAvatar";
import { Icon } from "@/components/Icon";
import { Sheet } from "@/components/Sheet";
import { SubButton } from "@/components/Dock";
import { MOCK_PHOTOS, repBlock, type MockPhoto } from "./mockPhotos";

/**
 * 오늘 알림장 만들기의 '오늘 사진' 칸 (기획서 FR-15 알림장 사진 정리).
 * 사진을 올리면 흐린 사진을 빼고 아이별로 나눈 결과를 보여 주고, 대표 사진 2장(식단 1, 활동 1)을 고른 뒤 선생님이 확인한다.
 * 사진 AI API가 붙기 전에도 빈 상태부터 분류·대표 사진 선택·최종 확인까지
 * 프론트 흐름을 확인할 수 있게 한다. 현재 사진 결과는 가상 자료 어댑터에서 오며,
 * 서버 계약이 확정되면 어댑터만 교체한다.
 */
export type PreparedNotePhotos = { loaded: boolean; out: string[]; back: string[]; rep: string | null; approved: boolean };
type Saved = PreparedNotePhotos;
const EMPTY: Saved = { loaded: false, out: [], back: [], rep: null, approved: false };
const key = (cid: string, date: string) => `yuchion.notePhotos.${cid}.${date}`;

function load(cid: string, date: string): Saved {
  try {
    const v = JSON.parse(localStorage.getItem(key(cid, date)) ?? "null");
    if (!v || typeof v !== "object") return EMPTY;
    return { loaded: !!v.loaded, out: Array.isArray(v.out) ? v.out : [], back: Array.isArray(v.back) ? v.back : [], rep: typeof v.rep === "string" ? v.rep : null, approved: !!v.approved };
  } catch {
    return EMPTY;
  }
}

/** 작성 화면에서 확정한 사진을 개별 알림장·발송 확인 화면이 같은 방식으로 읽는다. */
export const loadPreparedNotePhotos = (cid: string, date: string) => load(cid, date);

/** 사진 API 연결 전 작성 단계에서 확정한 결과. 서버 photos가 오면 기존 NotePhotos가 우선한다. */
export function PreparedPhotoPreview({ cid, date, compact = false }: { cid: string; date: string; compact?: boolean }) {
  const saved = load(cid, date);
  if (!saved.approved) return null;
  const rep = MOCK_PHOTOS.find((photo) => photo.id === saved.rep) ?? MOCK_PHOTOS.find((photo) => !repBlock(photo, photo.blur ? !saved.back.includes(photo.id) : saved.out.includes(photo.id)));
  if (!rep) return null;
  return (
    <section className={compact ? "rounded-lg bg-g p-3" : "mb-4"} aria-label="확정한 오늘 사진">
      <div className="mb-2 flex items-center justify-between gap-2 text-footnote font-semibold text-ink2">
        <span>확정한 오늘 사진</span>
        <span className="inline-flex items-center gap-1 text-ok"><Icon name="check" className="size-3.5" />선생님 확인</span>
      </div>
      <div className={`grid items-center gap-3 ${compact ? "grid-cols-[72px_1fr]" : "grid-cols-[112px_1fr]"}`}>
        <img src={rep.src} alt="오늘 활동 대표 사진" className="aspect-[4/3] w-full rounded-md object-cover" />
        <div>
          <b className="text-callout">오늘 활동 대표 사진</b>
          <p className="mt-0.5 text-footnote leading-relaxed text-ink2">알림장을 보내면 식단 사진과 함께 보호자에게 보여요.</p>
        </div>
      </div>
    </section>
  );
}

export function NotePhotos({ cid, date }: { cid: string; date: string }) {
  const kids = useChildren(cid);
  const meal = useMealPhoto(date);
  const [s, setS] = useState<Saved>(() => load(cid, date));
  const [busy, setBusy] = useState(false);
  const [sheet, setSheet] = useState<{ title: string; ids: string[] } | null>(null);
  const [pick, setPick] = useState(false);
  const [showKids, setShowKids] = useState(false);

  useEffect(() => {
    try {
      localStorage.setItem(key(cid, date), JSON.stringify(s));
    } catch {
      /* 저장이 막혀도 이번 화면에서는 동작 */
    }
  }, [cid, date, s]);

  /* API 연결 전 미리보기에서만 정리 진행 상태를 재현한다. */
  useEffect(() => {
    if (!busy) return;
    const t = setTimeout(() => { setBusy(false); setS({ ...EMPTY, loaded: true }); }, 1400);
    return () => clearTimeout(t);
  }, [busy]);

  const names = useMemo(() => Object.fromEntries((kids.data ?? []).map((k) => [k.id, k])), [kids.data]);
  const isOut = (ph: MockPhoto) => (ph.blur ? !s.back.includes(ph.id) : s.out.includes(ph.id));
  const kept = MOCK_PHOTOS.filter((ph) => !isOut(ph));
  const dropped = MOCK_PHOTOS.filter(isOut);
  const blurry = MOCK_PHOTOS.filter((ph) => ph.blur);
  const eligible = (ph: MockPhoto) => !repBlock(ph, isOut(ph));
  const repId = s.rep && eligible(MOCK_PHOTOS.find((ph) => ph.id === s.rep)!) ? s.rep : (MOCK_PHOTOS.find(eligible)?.id ?? null);
  const rep = MOCK_PHOTOS.find((ph) => ph.id === repId) ?? null;

  /* 아이별로 나눈 결과: 처음 나온 순서대로 */
  const byKid = useMemo(() => {
    const m = new Map<string, { name: string; photos: MockPhoto[] }>();
    for (const ph of kept) for (const k of ph.kids) {
      const g = m.get(k.id) ?? { name: names[k.id]?.display_name ?? k.name, photos: [] };
      g.photos.push(ph);
      m.set(k.id, g);
    }
    return [...m.entries()];
  }, [kept, names]);
  const shared = kept.filter((ph) => !ph.kids.length).length;

  /* 사진을 바꾸면 선생님 확인을 다시 받는다 */
  const edit = (fn: (p: Saved) => Saved) => setS((p) => ({ ...fn(p), approved: false }));
  const toggle = (ph: MockPhoto) =>
    edit((p) => (ph.blur ? { ...p, back: isOut(ph) ? [...p.back, ph.id] : p.back.filter((x) => x !== ph.id) } : { ...p, out: isOut(ph) ? p.out.filter((x) => x !== ph.id) : [...p.out, ph.id] }));

  const head = (
    <div className="mb-2 mt-5 flex items-baseline justify-between px-1 text-footnote font-semibold text-ink2">
      <span>오늘 사진</span>
      {s.loaded && !busy && <span>{MOCK_PHOTOS.length}장</span>}
    </div>
  );

  if (busy)
    return (
      <>
        {head}
        <section aria-busy="true" className="rounded-lg bg-card p-3 shadow-card">
          <p className="text-callout font-semibold">사진을 살펴보고 있어요</p>
          <p className="mt-0.5 text-footnote text-ink2">흐린 사진을 가리고 아이별로 나누는 중이에요</p>
          <div className="mt-3 grid grid-cols-4 gap-1.5">
            {Array.from({ length: 8 }, (_, i) => <div key={i} className="skel aspect-square rounded-md" />)}
          </div>
        </section>
      </>
    );

  if (!s.loaded)
    return (
      <>
        {head}
        <section className="rounded-lg bg-card p-4 shadow-card">
          <p className="text-callout font-semibold">오늘 활동 사진을 올려 주세요</p>
          <p className="mt-1 text-footnote text-ink2">흐린 사진은 빼고 아이별로 나눠 드려요. 알림장에 붙일 사진은 선생님이 확인한 뒤에 들어가요.</p>
          <SubButton className="mt-3" onClick={() => setBusy(true)}>
            <Icon name="photo" className="size-4" />
            사진 올리기
          </SubButton>
          <p className="mt-2 text-caption text-ink2">프론트 미리보기에서는 가상 사진 {MOCK_PHOTOS.length}장으로 정리 결과를 보여 드려요.</p>
        </section>
      </>
    );

  const grid = (ids: string[]) => MOCK_PHOTOS.filter((ph) => ids.includes(ph.id));
  const tile = (ph: MockPhoto, i: number) => (
    <li key={ph.id} className="grid gap-1">
      <img src={ph.src} alt={`사진 ${i + 1}`} draggable={false} className={`aspect-square w-full rounded-md object-cover ${isOut(ph) ? "opacity-50" : ""}`} />
      <span className="text-caption text-ink2">{ph.blur ? (ph.blur === "shake" ? "흔들렸어요" : "초점이 흐려요") : ph.kids.length ? ph.kids.map((k) => names[k.id]?.display_name ?? k.name).join(", ") : "반 공통"}</span>
      <button type="button" onClick={() => toggle(ph)} className="h-8 rounded-md bg-fill text-footnote font-semibold active:scale-[.97]">
        {isOut(ph) ? "되살리기" : "빼기"}
      </button>
    </li>
  );

  return (
    <>
      {head}
      <section className="rounded-lg bg-card p-3 shadow-card">
        <p className="text-callout font-semibold">{MOCK_PHOTOS.length}장을 살펴봤어요</p>
        <p className="mt-0.5 text-footnote text-ink2">
          흐린 사진 {blurry.length}장은 {blurry.every(isOut) ? "뺐어요" : "빼지 않았어요"}. {kept.length}장 중 {kept.length - shared}장은 아이 {byKid.length}명으로 나눴고{shared ? `, ${shared}장은 반 공통으로 뒀어요` : " 나머지는 반 공통이에요"}
        </p>

        <div className="mt-3 grid grid-cols-2 gap-2">
          <figure className="grid content-start gap-1.5">
            <div className="aspect-[4/3] overflow-hidden rounded-md bg-fill">
              {meal.data ? <AuthPhoto photo={meal.data} alt="오늘 식단 참고 이미지" className="size-full" /> : <div className="grid size-full place-items-center px-2 text-center text-caption text-ink2">{meal.isLoading ? "불러오는 중이에요" : "오늘 식단 사진이 없어요"}</div>}
            </div>
            <figcaption>
              <b className="block text-footnote">식단</b>
              <span className="text-caption text-ink2">참고 이미지예요. 실제 식판 사진이 아니에요</span>
            </figcaption>
          </figure>
          <figure className="grid content-start gap-1.5">
            <div className="aspect-[4/3] overflow-hidden rounded-md bg-fill">
              {rep ? <img src={rep.src} alt="오늘 활동 대표 사진" draggable={false} className="size-full object-cover" /> : <div className="grid size-full place-items-center px-2 text-center text-caption text-ink2">고를 수 있는 사진이 없어요</div>}
            </div>
            <figcaption className="flex items-start justify-between gap-1">
              <span>
                <b className="block text-footnote">오늘 활동</b>
                <span className="text-caption text-ink2">AI 추천 · 한 아이가 두드러지지 않는 사진</span>
              </span>
            </figcaption>
            <SubButton small tone="gray" className="justify-self-start" onClick={() => setPick(true)}>다른 사진 고르기</SubButton>
          </figure>
        </div>
      </section>

      <div className="mb-2 mt-5 flex items-baseline justify-between px-1 text-footnote font-semibold text-ink2">
        <span>아이별로 나눈 사진</span>
        <span>{byKid.length}명</span>
      </div>
      <section className="overflow-hidden rounded-lg bg-card shadow-card">
        <ul>
          {(showKids ? byKid : byKid.slice(0, 4)).map(([id, g]) => (
            <li key={id} className="[&+&]:border-t [&+&]:border-sep">
              <button type="button" onClick={() => setSheet({ title: `${g.name}의 사진 ${g.photos.length}장`, ids: g.photos.map((ph) => ph.id) })} className="flex min-h-14 w-full items-center gap-3 px-3 py-2 text-left active:bg-fill">
                <ChildAvatar name={g.name} photo={names[id]?.profile_photo} size={32} textClass="text-footnote" rounded="rounded-sm" />
                <span className="min-w-0 flex-1">
                  <b className="block text-headline font-semibold">{g.name}</b>
                  <span className="text-footnote text-ink2">{g.photos.length}장</span>
                </span>
                <span className="flex shrink-0 -space-x-2">
                  {g.photos.slice(0, 3).map((ph) => <img key={ph.id} src={ph.src} alt="" draggable={false} className="size-9 rounded-sm border-2 border-card object-cover" />)}
                </span>
                <Icon name="chevR" className="size-4 text-ink2" />
              </button>
            </li>
          ))}
        </ul>
        {byKid.length > 4 && (
          <div className="border-t border-sep px-3 py-2.5">
            <button type="button" className="inline-flex min-h-9 items-center gap-1 text-footnote font-semibold text-ink2" onClick={() => setShowKids((v) => !v)} aria-expanded={showKids}>
              {showKids ? "접기" : `${byKid.length - 4}명 더 보기`}
              <Icon name="chevR" className={`size-3.5 ${showKids ? "-rotate-90" : "rotate-90"}`} />
            </button>
          </div>
        )}
      </section>

      {!!dropped.length && (
        <button type="button" onClick={() => setSheet({ title: `뺀 사진 ${dropped.length}장`, ids: dropped.map((ph) => ph.id) })} className="mt-3 flex min-h-11 w-full items-center justify-between rounded-lg bg-card px-3 text-footnote font-semibold shadow-card active:bg-fill">
          <span>뺀 사진 {dropped.length}장 보기</span>
          <Icon name="chevR" className="size-4 text-ink2" />
        </button>
      )}

      <div className="mt-3 flex items-center justify-between gap-3 rounded-lg bg-card p-3 shadow-card">
        {s.approved ? (
          <>
            <span className="inline-flex items-center gap-1.5 text-callout font-semibold text-ok">
              <Icon name="check" className="size-4" />
              사진을 확인했어요
            </span>
            <SubButton small tone="gray" onClick={() => setS((p) => ({ ...p, approved: false }))}>확인 취소</SubButton>
          </>
        ) : (
          <>
            <span className="min-w-0 text-footnote text-ink2">확인하면 알림장에 붙어요. 확인하지 않으면 사진 없이 만들어요.</span>
            <SubButton className="shrink-0" onClick={() => setS((p) => ({ ...p, approved: true, rep: repId }))}>사진 확인</SubButton>
          </>
        )}
      </div>
      <p className="mt-1.5 px-1 text-caption text-ink2">현재는 프론트 미리보기용 가상 사진이에요. 사진 API가 연결되면 같은 화면에 원의 오늘 사진이 나와요.</p>

      <Sheet open={!!sheet} onClose={() => setSheet(null)} title={sheet?.title ?? ""}>
        <ul className="grid max-h-[60vh] grid-cols-3 gap-2 overflow-y-auto">{grid(sheet?.ids ?? []).map(tile)}</ul>
      </Sheet>

      <Sheet open={pick} onClose={() => setPick(false)} title="오늘 활동 대표 사진">
        <p className="text-footnote text-ink2">한 아이가 크게 나온 사진은 대표 사진으로 쓰지 않아요.</p>
        <ul className="grid max-h-[55vh] grid-cols-3 gap-2 overflow-y-auto">
          {MOCK_PHOTOS.map((ph, i) => {
            const why = repBlock(ph, isOut(ph));
            return (
              <li key={ph.id} className="grid gap-1">
                <button type="button" disabled={!!why} onClick={() => { edit((p) => ({ ...p, rep: ph.id })); setPick(false); }} aria-pressed={ph.id === repId} aria-label={`사진 ${i + 1}${why ? `, ${why}` : ""}`} className={`overflow-hidden rounded-md border-2 ${ph.id === repId ? "border-accent" : "border-transparent"} disabled:opacity-40`}>
                  <img src={ph.src} alt="" draggable={false} className="aspect-square w-full object-cover" />
                </button>
                <span className="text-caption text-ink2">{why ?? (ph.id === repId ? "고른 사진" : "고를 수 있어요")}</span>
              </li>
            );
          })}
        </ul>
      </Sheet>
    </>
  );
}
