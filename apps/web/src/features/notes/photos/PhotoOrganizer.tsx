import { useMemo, useRef, useState } from "react";
import { useAiPhotoBatch, type AiPhoto, type PhotoKind } from "@/api/virtualPhotos";
import { Button } from "@/components/Button";
import { Icon } from "@/components/Icon";
import { NotePhotoImg } from "@/components/NotePhotoImg";
import { useToast } from "@/components/Toast";
import { useNotePhotoSelection } from "./selection";

const KIND_LABEL: Record<PhotoKind, string> = { solo: "한 명", small_group: "소수", group: "단체", class_wide: "반 전체", no_face: "얼굴 없음", unknown: "반 밖 아이", blurry: "흐림" };

/**
 * 알림장 만들기의 '오늘 사진' 칸 (기획서 FR-15 알림장 사진 정리, 선생님 화면).
 * 사진을 불러오면 사진 AI가 흐린 사진과 우리 반이 아닌 아이가 나온 사진을 빼고 아이별로 정리한다.
 * 정리 결과를 보여 주고, 대표 사진 선택은 활동 문장을 확인한 뒤 RepresentativePhotoPicker에서 이어 간다.
 * 지금은 팀의 가상 사진과 정답표로 정리 결과를 만든다(서버 사진 AI가 연결되면 어댑터만 바꾼다).
 */
export function PhotoOrganizer({ cid, date }: { cid: string; date: string }) {
  const [sel, set] = useNotePhotoSelection(cid, date);
  const batch = useAiPhotoBatch(date);
  const [working, setWorking] = useState(false);
  const lock = useRef(false);

  const photos = batch.data ?? [];
  const kept = photos.filter((p) => p.keep);
  const dropped = photos.filter((p) => !p.keep);
  const blur = dropped.filter((p) => p.dropReason === "blur");
  const unknown = dropped.filter((p) => p.dropReason === "unknown");
  const byChild = useMemo(() => {
    const m = new Map<string, number>();
    kept.forEach((p) => p.names.forEach((n) => m.set(n, (m.get(n) ?? 0) + 1)));
    return [...m].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "ko"));
  }, [kept]);

  const start = () => {
    if (lock.current || !batch.data) return;
    lock.current = true;
    setWorking(true);
    setTimeout(() => {
      set({ loaded: true, repId: null, confirmed: false });
      setWorking(false);
      lock.current = false;
    }, 1400);
  };

  return (
    <section className="mt-4" aria-label="오늘 사진">
      <div className="mb-2 flex items-center justify-between px-1 text-footnote font-semibold text-ink2">
        <span>1. 오늘 사진 정리</span>
        <span className="flex items-center gap-1.5"><span className="rounded-full bg-fill px-2 py-0.5 text-caption font-bold text-ink2">가상 사진</span><span className="rounded-full bg-fill px-2 py-0.5 text-caption font-bold text-ink2">선택</span></span>
      </div>

      {!sel.loaded ? (
        <div className="grid gap-3 rounded-lg bg-card p-4 shadow-card">
          <div className="flex items-start gap-3">
            <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-tint text-accent-ink"><Icon name="photo" className="size-5" /></span>
            <p className="text-footnote leading-relaxed text-ink2">사진을 불러오면 사진 AI가 흐린 사진과 우리 반이 아닌 아이가 나온 사진을 빼고 아이별로 정리해요. 대표 사진은 선생님이 확인해요.</p>
          </div>
          <Button variant="tinted" loading={working} disabled={!batch.data} onClick={start}>{working ? "사진 AI가 정리하고 있어요" : batch.isError ? "사진을 불러오지 못했어요" : "오늘 사진 불러오기"}</Button>
        </div>
      ) : (
        <div className="grid gap-3 rounded-lg bg-card p-4 shadow-card">
          <p className="text-callout font-semibold">{photos.length}장을 살펴봤어요 <span className="font-normal text-ink2">· 정리 {kept.length}장 · 뺀 사진 {dropped.length}장</span></p>

          <details className="rounded-md bg-g px-3 py-2">
            <summary className="cursor-pointer text-footnote font-semibold">빼 둔 사진 {dropped.length}장 <span className="font-normal text-ink2">· 흐린 사진 {blur.length}장, 우리 반이 아닌 아이 {unknown.length}장</span></summary>
            <ul className="mt-2 grid grid-cols-5 gap-1">
              {dropped.map((p) => (
                <li key={p.id} className="relative overflow-hidden rounded">
                  <NotePhotoImg url={p.url} alt="" className="aspect-square w-full opacity-50" />
                  <span className="absolute inset-x-0 bottom-0 bg-ink/70 text-center text-[9px] font-bold text-card">{p.dropReason === "blur" ? "흐림" : "반 밖"}</span>
                </li>
              ))}
            </ul>
          </details>

          <details className="rounded-md bg-g px-3 py-2">
            <summary className="cursor-pointer text-footnote font-semibold">아이별로 나눈 사진 <span className="font-normal text-ink2">· {byChild.length}명</span></summary>
            <ul className="mt-2 flex flex-wrap gap-1.5">
              {byChild.map(([n, c]) => <li key={n} className="rounded-full bg-card px-2.5 py-1 text-footnote font-semibold">{n} <span className="tabular-nums text-ink2">{c}</span></li>)}
              {kept.filter((p) => p.names.length === 0).length > 0 && <li className="rounded-full bg-card px-2.5 py-1 text-footnote font-semibold">아이 없음 <span className="tabular-nums text-ink2">{kept.filter((p) => p.names.length === 0).length}</span></li>}
            </ul>
          </details>

        </div>
      )}
    </section>
  );
}

/** 활동 초안을 다듬은 뒤 알림장에 함께 보낼 대표 사진을 고른다. */
export function RepresentativePhotoPicker({ cid, date }: { cid: string; date: string }) {
  const toast = useToast();
  const [sel, set] = useNotePhotoSelection(cid, date);
  const batch = useAiPhotoBatch(date);
  const [agree, setAgree] = useState(false);
  const [hint, setHint] = useState("");
  const lock = useRef(false);
  const kept = (batch.data ?? []).filter((photo) => photo.keep);
  const rep = kept.find((photo) => photo.id === sel.repId);

  if (!sel.loaded) return null;

  const choose = (photo: AiPhoto) => {
    if (!photo.repOk) {
      setHint(`${photo.repWhy ?? "대표 사진으로 쓸 수 없는 사진이에요"}. 단체 사진이나 여러 아이가 함께 나온 사진을 골라 주세요.`);
      return;
    }
    setHint("");
    setAgree(false);
    set({ repId: photo.id, confirmed: false });
  };
  const confirm = () => {
    if (lock.current || !rep || !agree) return;
    lock.current = true;
    set({ confirmed: true });
    toast({ kind: "ok", title: "대표 사진을 확정했어요", sub: "알림장을 보내면 식단 사진과 함께 가요" });
    setTimeout(() => (lock.current = false), 400);
  };

  return (
    <section className="mt-5" aria-label="알림장 대표 사진">
      <div className="mb-2 flex items-center justify-between px-1 text-footnote font-semibold text-ink2">
        <span>4. 알림장 대표 사진</span>
        <span className="rounded-full bg-fill px-2 py-0.5 text-caption font-bold text-ink2">선택</span>
      </div>
      <div className="grid gap-3 rounded-lg bg-card p-4 shadow-card">
        <div>
          <p className="mb-1.5 text-footnote font-semibold text-ink2">가정에 함께 보낼 활동 사진을 골라 주세요</p>
          <ul className="grid grid-cols-3 gap-1.5">
            {kept.map((photo) => {
              const on = photo.id === sel.repId;
              return (
                <li key={photo.id}>
                  <button type="button" onClick={() => choose(photo)} aria-pressed={on} aria-label={`${KIND_LABEL[photo.kind]} 사진${photo.names.length ? `, ${photo.names.join(" ")}` : ""}${photo.repOk ? "" : ", 대표 사진으로 쓸 수 없어요"}`} className={`relative block w-full overflow-hidden rounded-md transition-transform duration-150 active:scale-[.97] ${on ? "ring-[3px] ring-accent" : ""}`}>
                    <NotePhotoImg url={photo.url} alt="" className={`aspect-square w-full ${photo.repOk ? "" : "opacity-60"}`} />
                    <span className="absolute bottom-1 left-1 rounded-full bg-ink/75 px-1.5 py-0.5 text-[10px] font-bold text-card">{KIND_LABEL[photo.kind]}</span>
                    {photo.check && <span className="absolute right-1 top-1 rounded-full bg-card px-1.5 py-0.5 text-[10px] font-bold text-danger">확인 {photo.similarity}%</span>}
                    {on && <span className="absolute left-1 top-1 grid size-5 place-items-center rounded-full bg-accent text-on-accent"><Icon name="check" className="size-3.5" /></span>}
                    {!photo.repOk && <span className="absolute right-1 bottom-1 grid size-5 place-items-center rounded-full bg-ink/75 text-card"><Icon name="lock" className="size-3" /></span>}
                  </button>
                </li>
              );
            })}
          </ul>
          {hint && <p role="status" className="mt-2 text-footnote font-medium text-danger">{hint}</p>}
        </div>

        <div className="rounded-lg border border-dashed border-line p-3">
          <p className="text-footnote font-semibold text-ink2">알림장에 담을 사진</p>
          <div className="mt-2 grid grid-cols-2 gap-2">
            <div>
              <p className="mb-1 text-caption font-bold text-accent-ink">활동 사진</p>
              {rep ? <NotePhotoImg url={rep.url} alt="고른 활동 대표 사진" className="aspect-[4/3] w-full rounded-md" /> : <div className="grid aspect-[4/3] place-items-center rounded-md bg-fill px-2 text-center text-caption text-ink2">아직 고르지 않았어요</div>}
            </div>
            <div>
              <p className="mb-1 text-caption font-bold text-accent-ink">식단 사진</p>
              <div className="grid aspect-[4/3] place-items-center rounded-md bg-ok-tint px-2 text-center text-caption text-ok">오늘 식단 참고 이미지가 들어가요</div>
            </div>
          </div>
          {sel.confirmed && rep ? (
            <div className="mt-3 flex items-center justify-between gap-2 rounded-md bg-ok-tint px-3 py-2.5">
              <span className="flex items-center gap-1.5 text-footnote font-semibold text-ok"><Icon name="check" className="size-4" />대표 사진을 확정했어요</span>
              <button type="button" onClick={() => { set({ confirmed: false }); setAgree(false); }} className="h-8 rounded-md px-2 text-footnote font-semibold text-accent-ink active:scale-[.97]">다시 고르기</button>
            </div>
          ) : (
            <div className="mt-3 grid gap-2.5">
              <label className="flex items-start gap-2 text-footnote leading-snug">
                <input type="checkbox" checked={agree} disabled={!rep} onChange={(event) => setAgree(event.target.checked)} className="mt-0.5 size-4 shrink-0 accent-[var(--accent)]" />
                <span>특정 아이가 두드러지지 않는 사진이에요. 나온 아이들의 사진 공개 범위를 확인했어요.</span>
              </label>
              <Button onClick={confirm} lockedReason={!rep ? "대표 사진을 먼저 골라 주세요" : !agree ? "위 내용을 확인해 주세요" : undefined}>대표 사진 확정</Button>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
