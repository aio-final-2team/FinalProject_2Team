import { useEffect, useRef, useState } from "react";
import { PrimaryButton, SubButton } from "@/components/Dock";
import { Sheet } from "@/components/Sheet";
import type { RecordEntry } from "./store";

const QUICK = ["점심 다 먹음", "점심 반 남김", "낮잠 짧음", "친구 도와줌", "블록놀이 집중", "컨디션 좋음"];
/** 빠른 버튼 묶음. 화면이 오늘 식단·행사·시간대와 자주 쓴 기록으로 채워 준다. 없으면 기본 6개 */
export type QuickGroup = { title: string; items: string[]; /** 이 묶음을 고른 근거(버터 칩). 화면 코드가 고른 것이라 AI라고 부르지 않는다(12/07 성주) */ sources?: string[] };

/** 저장하지 않고 닫은 글을 아이 이름별로 기억한다. 저장하면 지운다 */
const unsaved = new Map<string, { picked: string[]; text: string }>();

/** A-02 한 줄 기록 시트: 빠른 버튼 + 한 줄 (디자인 시스템 7.13 시트) */
export type Mate = { id: string; name: string };
/** 12/02 시안 2A·4B: '함께한 아이'를 더하면 아이마다 같은 글을 남기고, 오늘 기록을 누르면 고친다 */
export function RecordSheet({ name, entries, open, onClose, onSave, onRemove, onEdit, mates = [], selfId, groups }: { groups?: QuickGroup[]; name: string; entries: RecordEntry[]; open: boolean; onClose: () => void; /** 저장이 실패하면 거절하는 약속을 돌려준다. 그러면 시트가 쓴 글을 그대로 둔다 */ onSave: (text: string, withIds: string[]) => Promise<unknown>; onRemove?: (index: number) => void; onEdit?: (index: number, text: string) => Promise<unknown>; mates?: Mate[]; selfId?: string }) {
  const [withIds, setWithIds] = useState<string[]>([]);
  const [pick, setPick] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);
  const [picked, setPicked] = useState<string[]>(() => unsaved.get(name)?.picked ?? []);
  const [text, setText] = useState(() => unsaved.get(name)?.text ?? "");
  const close = () => {
    /* 고치던 중에 닫으면 고치기만 그만둔다(새 기록 임시 저장에 섞지 않음) */
    if (editing !== null) { setEditing(null); setText(""); onClose(); return; }
    if (picked.length || text.trim()) unsaved.set(name, { picked, text });
    else unsaved.delete(name);
    onClose();
  };
  const saved = useRef(false); /* 닫히는 동안 한 번 더 눌려도 기록은 한 번만 남긴다 */
  const shown = useRef(open); /* 저장하는 동안 닫고 다른 아이를 열었으면 그 시트를 닫지 않는다 */
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (open) saved.current = false; shown.current = open; return () => { shown.current = false; }; }, [open]);
  const save = async () => {
    const t = [...picked, text.trim()].filter(Boolean).join(", ");
    if (!t || saved.current) return;
    saved.current = true;
    setBusy(true);
    try {
      await (editing !== null && onEdit ? onEdit(editing, t) : onSave(t, withIds));
    } catch {
      saved.current = false; /* 실패 안내는 부른 쪽 토스트가 한다. 쓴 글은 그대로 두고 다시 누르게 한다 */
      return;
    } finally {
      setBusy(false);
    }
    setEditing(null);
    setWithIds([]);
    unsaved.delete(name);
    setPicked([]);
    setText("");
    if (shown.current) onClose();
  };
  return (
    <Sheet open={open} onClose={close} title={editing !== null ? `${name} 기록 고치기` : `${name} 기록 남기기`}>
      {/* 고치기(12/02 시안 B): 누른 기록만 입력칸으로 올라오고 [지우기][고친 내용 저장] */}
      {editing !== null ? (
        <p className="-mt-1 text-footnote text-ink2">{entries[editing]?.at}에 쓴 기록이에요. 고치면 지금 시각으로 바뀌어요.</p>
      ) : entries.length ? (
        <ul className="overflow-hidden rounded-md bg-g" aria-label="오늘 기록">
          {entries.map((e, i) => (
            <li key={`${e.at}-${i}`} className="flex items-center gap-2 border-b border-sep px-3 py-2 text-footnote last:border-0">
              <span className="shrink-0 tabular-nums text-ink2">{e.at}</span>
              <button type="button" onClick={() => { setEditing(i); setPicked([]); setText(e.text); }} className={`min-w-0 flex-1 text-left ${editing === i ? "font-semibold text-accent-ink" : ""}`} >{e.text}</button>
              {/* 12/08 성주: 줄 끝은 '고치기'. 지우기는 고치기 화면 안에서 */}
              <button type="button" onClick={() => { setEditing(i); setPicked([]); setText(e.text); }} className="h-8 shrink-0 rounded-md px-2 font-semibold text-accent-ink active:scale-[.97]" aria-label={`${e.at} 기록 고치기`}>
                고치기
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-footnote text-ink2">오늘 아직 기록이 없어요</p>
      )}
      {editing === null && (groups?.length ? groups : [{ title: "", items: QUICK }]).map((g) => (
        <div key={g.title || "기본"} className="grid gap-1.5">
          {g.title && (
            <span className="flex flex-wrap items-center gap-1.5">
              <span className="text-caption font-bold text-ink2">{g.title}</span>
            </span>
          )}
          <div className="flex flex-wrap gap-2" role="group" aria-label={g.title || "빠른 기록"}>
            {g.items.map((q) => {
              const on = picked.includes(q);
              return (
                <button key={q} type="button" aria-pressed={on} onClick={() => setPicked((p) => (on ? p.filter((x) => x !== q) : [...p, q]))} className={`h-9 rounded-full border px-3 text-footnote font-semibold transition-colors ${on ? "border-accent bg-tint text-accent-ink" : "border-sep bg-card text-ink"}`}>
                  {q}
                </button>
              );
            })}
          </div>
        </div>
      ))}
      {editing === null && mates.length > 0 && (
        <div className="grid gap-1.5">
          <span className="text-footnote font-semibold">함께한 아이</span>
          <div className="flex flex-wrap gap-1.5">
            <span className="inline-flex h-8 items-center rounded-full bg-tint px-3 text-footnote font-semibold text-accent-ink">{name}</span>
            {withIds.map((id) => (
              <button key={id} type="button" onClick={() => setWithIds((w) => w.filter((x) => x !== id))} className="inline-flex h-8 items-center rounded-full bg-tint px-3 text-footnote font-semibold text-accent-ink" aria-label={`${mates.find((m) => m.id === id)?.name} 빼기`}>
                {mates.find((m) => m.id === id)?.name} ×
              </button>
            ))}
            <button type="button" onClick={() => setPick((v) => !v)} className="inline-flex h-8 items-center rounded-full bg-fill px-3 text-footnote font-semibold">+ 더하기</button>
          </div>
          {pick && (
            <div className="flex max-h-32 flex-wrap gap-1.5 overflow-auto rounded-md bg-g p-2">
              {mates.filter((m) => m.id !== selfId && !withIds.includes(m.id)).map((m) => (
                <button key={m.id} type="button" onClick={() => setWithIds((w) => [...w, m.id])} className="h-8 rounded-full bg-card px-3 text-footnote font-semibold shadow-card">{m.name}</button>
              ))}
            </div>
          )}
        </div>
      )}
      <label className="grid gap-1.5">
        {editing === null && <span className="text-footnote font-semibold">한 줄 기록</span>}
        <input
          value={text}
          readOnly={busy}
          onChange={(e) => setText(e.target.value)}
         
          onKeyDown={(e) => { if (e.key === "Enter") void save(); }}
          placeholder="예: 블록으로 탑을 높이 쌓음"
          maxLength={200}
          className="h-12 rounded-md border-[1.5px] border-line bg-card px-3 text-body outline-none focus:border-accent focus:shadow-[0_0_0_3px_var(--tint)]"
        />
      </label>
      <div className="grid grid-cols-[1fr_2fr] gap-2">
        {editing !== null && onRemove ? (
          <SubButton tone="gray" className="h-[52px]" onClick={() => { const i = editing; setEditing(null); setText(""); onRemove(i); }}>
            지우기
          </SubButton>
        ) : (
          <SubButton tone="tint" className="h-[52px]" onClick={close}>
            닫기
          </SubButton>
        )}
        <PrimaryButton onClick={save} loading={busy} disabled={!picked.length && !text.trim()}>
          {editing !== null ? "고친 내용 저장" : withIds.length ? `${withIds.length + 1}명에게 남기기` : "기록 남기기"}
        </PrimaryButton>
      </div>
    </Sheet>
  );
}
