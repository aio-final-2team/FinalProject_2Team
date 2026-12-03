import { useRef, useState } from "react";
import { ApiError } from "@/api/client";
import { useClassPhotos } from "@/api/classPhotos";
import type { ActivityItem } from "@/domain/notes";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Button } from "@/components/Button";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import "./checkNote.css";
import { StepCard } from "./ui";
import { useSuggestActivities } from "./useSuggest";

const FIELD = "w-full rounded-md border-[1.5px] border-line bg-card px-3 text-body outline-none focus:border-accent focus:shadow-[0_0_0_3px_var(--tint)]";
const MAX_ITEMS = 6;

/**
 * 2단계 오늘 활동 (필수). 사진에서 찾은 활동 후보를 고르고(시안 2-A 글 중심 카드) 입력칸에 넣은 뒤 선생님이 고친다.
 * 사진이 없거나 AI가 실패해도 아래 입력칸에 직접 적어서 초안을 만들 수 있다.
 */
/** 안내 끝의 "맞는지 확인해 주세요."는 라벨·배지가 이미 말해서 빼고 근거만 보여 준다. 그것뿐이면 그대로 둔다 */
const coreNote = (note: string) => {
  const t = note.trim();
  const core = t.replace(/[\s,]*맞는지\s*(꼭\s*)?(확인|봐)\s*(해\s*)?주세요\.?$/, "").trim();
  return core || t;
};

export function ActivityCard({ cid, date, photoIds, items, setItems, manual, setManual, error }: { cid: string; date: string; photoIds: string[]; items: ActivityItem[]; setItems: (f: (cur: ActivityItem[]) => ActivityItem[]) => void; manual: string; setManual: (v: string) => void; error: string }) {
  const suggest = useSuggestActivities(cid, date, manual);
  const { day } = useClassPhotos(cid, date);
  const [pick, setPick] = useState<number[]>([]);
  const [note, setNote] = useState("");
  const [folded, setFolded] = useState(false); /* 넣은 뒤에는 후보 목록을 접는다 */
  const [added, setAdded] = useState(0);
  const listRef = useRef<HTMLDivElement>(null);
  const cands = suggest.data?.activities ?? [];
  const chosen = pick.map((i) => cands[i]).filter(Boolean);
  const photoOf = (id: string) => day.data?.items.find((p) => p.id === id);
  const failMsg = suggest.error instanceof ApiError && suggest.error.status === 403 ? suggest.error.message : "지금은 활동을 찾지 못했어요. 잠시 뒤 다시 해 보거나 직접 적어 주세요.";

  const find = () => {
    setPick([]);
    setNote("");
    setFolded(false);
    suggest.mutate(photoIds);
  };
  const insert = () => {
    const room = MAX_ITEMS - items.length - (manual.trim() ? 1 : 0);
    const add = chosen
      .filter((c) => !items.some((x) => x.title === c.title && x.text === c.text))
      .map((c) => ({ ...c, confirmed: true, cover_photo_id: null, sources: c.confirmed ? c.sources : [...new Set([...c.sources, "teacher" as const])] }));
    if (add.length > room) {
      setNote(`활동은 직접 적은 글과 합쳐 ${MAX_ITEMS}개까지 담을 수 있어요.`);
      return;
    }
    setNote("");
    setItems((cur) => [...cur, ...add]);
    setPick([]);
    setAdded(add.length);
    setFolded(true);
    requestAnimationFrame(() => listRef.current?.scrollIntoView({ behavior: "smooth", block: "center" }));
  };

  return (
    <StepCard id="step-activity" title="오늘 활동" tag="필수" tone="req" sub={SHOW_OPTIONAL_FEATURES && photoIds.length ? "사진에서 찾은 활동이에요. 쓸 것을 골라 주세요." : "오늘 반에서 한 활동을 적어 주세요. 모든 아이 초안의 첫 문장이 돼요."}>
      {SHOW_OPTIONAL_FEATURES && (
        <>
          {!suggest.data && !suggest.isPending && !suggest.isError &&
            (photoIds.length ? (
              <Button type="button" variant="tinted" className="w-full" onClick={find}>
                사진 {photoIds.length}장에서 활동 찾기
              </Button>
            ) : (
              <p className="text-footnote text-ink2">사진을 올리면 사진 속 활동을 찾아 드려요.</p>
            ))}
          {suggest.isPending && (
            <div aria-busy className="grid gap-2" role="status">
              <p className="text-footnote text-ink2">사진을 보고 활동을 찾고 있어요.</p>
              <div className="skel h-16 rounded-2xl" />
              <div className="skel h-16 rounded-2xl" />
            </div>
          )}
          {suggest.isError && (
            <div role="alert" className="grid gap-2 rounded-2xl border-[1.5px] border-dashed border-line bg-page p-4 text-footnote text-ink2">
              <b className="text-callout text-ink">활동을 찾지 못했어요</b>
              <p>{failMsg}</p>
              <Button type="button" variant="tinted" size="sm" className="w-fit" onClick={find}>
                다시 찾기
              </Button>
            </div>
          )}
          {suggest.data && cands.length === 0 && (
            <div className="rounded-2xl border-[1.5px] border-dashed border-line bg-page p-4 text-footnote text-ink2">
              <b className="block text-callout text-ink">찾은 활동이 없어요</b>
              사진만으로는 활동을 알기 어려웠어요. 직접 적어 주세요.
            </div>
          )}
          {cands.length > 0 && folded && (
            <button type="button" onClick={() => setFolded(false)} className="flex h-11 w-full items-center justify-between rounded-2xl bg-g px-3 text-footnote font-semibold text-accent-ink">
              <span>{added > 0 ? `활동 ${added}개를 넣었어요` : "후보를 접었어요"}</span>
              <span>후보 다시 보기 ({cands.length}개) ›</span>
            </button>
          )}
          {cands.length > 0 && !folded && (
            <fieldset className="grid gap-2">
              <legend className="sr-only">사진에서 찾은 활동 후보</legend>
              {cands.some((c) => !c.confirmed) && (
                <p className="rounded-xl bg-lav-tint px-3 py-2 text-caption text-ink">
                  <b className="text-lav">확인이 필요해요</b>는 메모에 없고 사진에서만 보인 활동이에요. 실제로 했을 때만 골라 주세요.
                </p>
              )}
              {cands.map((c, i) => {
                const on = pick.includes(i);
                const done = items.some((x) => x.title === c.title && x.text === c.text);
                return (
                  <div key={i} className={`rounded-2xl border-[1.5px] p-3 ${on ? "border-accent bg-tint" : "border-line bg-card"}`}>
                    <label className="grid cursor-pointer grid-cols-[auto_1fr] gap-2.5">
                      <input type="checkbox" checked={on} disabled={done} onChange={(e) => setPick((cur) => (e.target.checked ? [...cur, i] : cur.filter((x) => x !== i)))} className="mt-0.5 size-5 accent-[var(--accent)]" />
                      <span>
                        <b className="block text-callout">
                          {c.title}
                          {done && <span className="ml-1.5 text-caption font-semibold text-ok">· 넣었어요</span>}
                          {!c.confirmed && <span className="ml-1.5 rounded-full bg-lav-tint px-2 py-0.5 text-caption font-bold text-lav">확인이 필요해요</span>}
                        </b>
                        <span className="mt-1 block text-body font-medium text-ink text-pretty">{c.text}</span>
                      </span>
                    </label>
                    {!c.confirmed && c.check_note && (
                      <p className="check-note mt-2 rounded-xl px-2.5 py-1.5 pl-2.5 text-caption font-semibold text-pretty ml-[30px]">
                        <b className="font-display font-bold">선생님만 봐요</b> {coreNote(c.check_note)}
                      </p>
                    )}
                    {!!c.photo_ids?.length && (
                      <div className="mt-2 flex items-center gap-1 pl-[30px]">
                        {c.photo_ids.slice(0, 4).map((id) => {
                          const p = photoOf(id);
                          return p ? <AuthPhoto key={id} photo={p} alt="" className="size-9 rounded-lg" /> : null;
                        })}
                        <small className="ml-1 text-caption text-ink3">근거 사진 {c.photo_ids.length}장</small>
                      </div>
                    )}
                  </div>
                );
              })}
              <Button type="button" variant="tinted" disabled={!chosen.length} onClick={insert}>
                {chosen.length ? `고른 활동 ${chosen.length}개 넣기` : "넣을 활동을 골라 주세요"}
              </Button>
              {note && (
                <p role="alert" className="text-footnote font-medium text-danger">
                  {note}
                </p>
              )}
            </fieldset>
          )}
        </>
      )}

      <div ref={listRef} className="scroll-mt-24">
      {items.length > 0 && <p className="mt-2.5 text-footnote text-ink2">넣은 글은 학부모 알림장에 그대로 가요. 읽고 고쳐 주세요.</p>}
      {items.map((item, index) => (
        <div key={`${item.title}-${index}`} className="mt-2.5 grid gap-1.5 rounded-2xl bg-g p-3">
          <label className="grid gap-1 text-footnote font-semibold">
            <span className="flex items-center justify-between gap-2">
              {item.title}
              <button type="button" aria-label={`${item.title} 빼기`} onClick={() => setItems((cur) => cur.filter((_, i) => i !== index))} className="inline-flex h-8 items-center gap-1 rounded-md px-2 text-caption font-semibold text-ink2 active:scale-[.97]">
                빼기
              </button>
            </span>
            <textarea value={item.text} rows={2} maxLength={500} className={`${FIELD} resize-none py-2`} onChange={(e) => { const text = e.target.value; setItems((cur) => cur.map((v, i) => (i === index ? { ...v, text } : v))); }} />
          </label>
        </div>
      ))}
      </div>
      <textarea
        id="note-activities"
        aria-label={items.length ? "직접 적는 반 활동" : "오늘 반 활동"}
        rows={2}
        maxLength={2000}
        value={manual}
        onChange={(e) => setManual(e.target.value)}
        placeholder="직접 적어도 돼요. 예: 가을 낙엽으로 왕관 만들기, 놀이터에서 술래잡기"
        className={`${FIELD} mt-2.5 resize-none py-2.5 ${error && !manual.trim() && !items.length ? "border-danger" : ""}`}
      />
      {error ? (
        <p role="alert" className="mt-1.5 text-footnote font-medium text-danger">
          {error}
        </p>
      ) : (
        <p className="mt-1.5 text-caption text-ink2">넣은 문장은 자유롭게 고칠 수 있어요. 사진 없이 직접 적어도 돼요.</p>
      )}
    </StepCard>
  );
}
