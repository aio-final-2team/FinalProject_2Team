import { useMemo, useRef, useState } from "react";
import { useChildren } from "@/api/notes";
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
 * 대표 사진(활동 1장)은 한 아이가 두드러지지 않는 사진만 고를 수 있고, 선생님이 확인해야 알림장에 담긴다.
 * 지금은 팀의 가상 사진과 정답표로 정리 결과를 만든다(서버 사진 AI가 연결되면 어댑터만 바꾼다).
 */
export function PhotoOrganizer({ cid, date }: { cid: string; date: string }) {
  const toast = useToast();
  const [sel, set] = useNotePhotoSelection(cid, date);
  const batch = useAiPhotoBatch(date);
  const roster = useChildren(cid).data ?? [];
  const [working, setWorking] = useState(false);
  const [agree, setAgree] = useState(false);
  const [hint, setHint] = useState("");
  const lock = useRef(false);

  const photos = batch.data ?? [];
  const kept = photos.filter((p) => p.keep);
  const dropped = photos.filter((p) => !p.keep);
  const blur = dropped.filter((p) => p.dropReason === "blur");
  const unknown = dropped.filter((p) => p.dropReason === "unknown");
  const rep = photos.find((p) => p.id === sel.repId);
  const byChild = useMemo(() => {
    const m = new Map<string, number>();
    kept.forEach((p) => p.names.forEach((n) => m.set(n, (m.get(n) ?? 0) + 1)));
    return [...m].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "ko"));
  }, [kept]);

  /* 사람 말 요약: 아이마다 최소 1장, 뺀 사진, 대표 후보에서 뺀 사진, 분류가 애매한 사진 */
  const keptNames = new Set(kept.flatMap((p) => p.names));
  const missing = roster.filter((k) => !keptNames.has(k.display_name)).map((k) => k.display_name);
  const covered = roster.length - missing.length;
  const soloKept = kept.filter((p) => !p.repOk).length;
  const uncertain = kept.filter((p) => p.check).length;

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

  const choose = (p: AiPhoto) => {
    if (!p.repOk) {
      setHint(`${p.repWhy ?? "대표 사진으로 쓸 수 없는 사진이에요"}. 단체 사진이나 여러 아이가 함께 나온 사진을 골라 주세요.`);
      return;
    }
    setHint("");
    setAgree(false);
    set({ repId: p.id, confirmed: false });
  };

  const reject = () => {
    setAgree(false);
    setHint("");
    set({ repId: null, confirmed: false });
  };

  const confirm = () => {
    if (lock.current || !rep || !agree) return;
    lock.current = true;
    set({ confirmed: true });
    toast({ kind: "ok", title: "대표 사진을 승인했어요", sub: "알림장을 보내면 식단 사진과 함께 가요" });
    setTimeout(() => (lock.current = false), 400);
  };

  return (
    <section className="mt-4" aria-label="오늘 사진">
      <div className="mb-2 flex items-center justify-between px-1 text-footnote font-semibold text-ink2">
        <span>오늘 사진</span>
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
          <ul className="grid gap-1.5 text-footnote leading-relaxed" aria-label="정리 결과 요약">
            {roster.length > 0 && (
              <li className="flex gap-2"><span aria-hidden className="text-accent-ink">•</span><span>{missing.length === 0 ? `${roster.length}명 모두 1장 이상 들어갔어요` : `${roster.length}명 중 ${covered}명이 1장 이상 들어갔어요. ${missing.slice(0, 3).join("·")}${missing.length > 3 ? ` 외 ${missing.length - 3}명` : ""}은 아직 사진이 없어요`}</span></li>
            )}
            <li className="flex gap-2"><span aria-hidden className="text-accent-ink">•</span><span>흐린 사진 {blur.length}장{unknown.length ? `, 우리 반이 아닌 아이가 나온 사진 ${unknown.length}장` : ""}을 뺐어요</span></li>
            {soloKept > 0 && <li className="flex gap-2"><span aria-hidden className="text-accent-ink">•</span><span>한 아이가 두드러진 사진 {soloKept}장은 대표 사진 후보에서 뺐어요</span></li>}
            {uncertain > 0 && <li className="flex gap-2"><span aria-hidden className="text-accent-ink">•</span><span>아이 분류가 애매한 사진 {uncertain}장은 '확인 N%'로 표시했어요</span></li>}
          </ul>
          <details className="rounded-md bg-g px-3 py-2">
            <summary className="cursor-pointer text-footnote font-semibold">카드 오기 전에 AI들이 한 일</summary>
            <ul className="mt-2 grid gap-2 text-footnote leading-relaxed">
              <li><b>사진 AI</b> {photos.length}장에서 흐린 사진과 우리 반이 아닌 아이를 빼고, 얼굴로 아이별로 나눠 {kept.length}장을 정리했어요</li>
              <li><b>사진 AI</b> 한 아이가 두드러진 사진은 대표 사진 후보에서 뺐어요</li>
              <li><b>검사 AI</b> 아이마다 사진 공개 범위 확인 <span className="rounded-full bg-fill px-2 py-0.5 text-caption font-bold text-ink2">연결 예정</span> <span className="text-ink2">· 지금은 선생님이 직접 확인해요</span></li>
            </ul>
          </details>

          <div>
            <p className="mb-1.5 text-footnote font-semibold text-ink2">대표 사진으로 쓸 활동 사진을 골라 주세요</p>
            <ul className="grid grid-cols-3 gap-1.5">
              {kept.map((p) => {
                const on = p.id === sel.repId;
                return (
                  <li key={p.id}>
                    <button type="button" onClick={() => choose(p)} aria-pressed={on} aria-label={`${KIND_LABEL[p.kind]} 사진${p.names.length ? `, ${p.names.join(" ")}` : ""}${p.repOk ? "" : ", 대표 사진으로 쓸 수 없어요"}`} className={`relative block w-full overflow-hidden rounded-md ${on ? "ring-[3px] ring-accent" : ""}`}>
                      <NotePhotoImg url={p.url} alt="" className={`aspect-square w-full ${p.repOk ? "" : "opacity-60"}`} />
                      <span className="absolute bottom-1 left-1 rounded-full bg-ink/75 px-1.5 py-0.5 text-[10px] font-bold text-card">{KIND_LABEL[p.kind]}</span>
                      {p.check && <span className="absolute right-1 top-1 rounded-full bg-card px-1.5 py-0.5 text-[10px] font-bold text-danger">확인 {p.similarity}%</span>}
                      {on && <span className="absolute left-1 top-1 grid size-5 place-items-center rounded-full bg-accent text-on-accent"><Icon name="check" className="size-3.5" /></span>}
                      {!p.repOk && <span className="absolute right-1 bottom-1 grid size-5 place-items-center rounded-full bg-ink/75 text-card"><Icon name="lock" className="size-3" /></span>}
                    </button>
                  </li>
                );
              })}
            </ul>
            {hint && <p role="status" className="mt-2 text-footnote font-medium text-danger">{hint}</p>}
          </div>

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

          <div className="rounded-lg border border-dashed border-line p-3">
            <p className="text-footnote font-semibold text-ink2">알림장에 담을 대표 사진</p>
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
                <span className="flex items-center gap-1.5 text-footnote font-semibold text-ok"><Icon name="check" className="size-4" />대표 사진을 승인했어요</span>
                <button type="button" onClick={() => { set({ confirmed: false }); setAgree(false); }} className="h-8 rounded-md px-2 text-footnote font-semibold text-accent-ink active:scale-[.97]">다시 고르기</button>
              </div>
            ) : (
              <div className="mt-3 grid gap-2.5">
                <label className="flex items-start gap-2 text-footnote leading-snug">
                  <input type="checkbox" checked={agree} disabled={!rep} onChange={(e) => setAgree(e.target.checked)} className="mt-0.5 size-4 shrink-0 accent-[var(--accent)]" />
                  <span>나온 아이들의 사진 공개 범위를 확인했어요.</span>
                </label>
                <div className="grid grid-cols-[1fr_2fr] gap-2">
                  <Button variant="gray" disabled={!rep} onClick={reject}>거절</Button>
                  <Button onClick={confirm} lockedReason={!rep ? "대표 사진을 먼저 골라 주세요" : !agree ? "공개 범위를 확인해 주세요" : undefined}>승인</Button>
                </div>
                <p className="text-caption text-ink2">승인하면 알림장에 활동 사진으로 담겨요. 거절하면 다시 골라요.</p>
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
