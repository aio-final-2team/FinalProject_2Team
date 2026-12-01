import { useState } from "react";
import { Button } from "@/components/Button";
import { Icon } from "@/components/Icon";
import { useNotePhotoSelection } from "./photos/selection";

/**
 * 오늘 알림장 만들기의 '사진에서 찾은 활동 제안' 화면 뼈대.
 * 실제 사진→활동 제안 API는 아직 없으므로 고정 예시를 분석 결과처럼 저장하거나 전송하지 않는다.
 * API가 연결되면 EXAMPLE_SUGGESTIONS를 응답 데이터로 바꾸고, 교사가 선택한 문장만 onApply로 넘긴다.
 */
const EXAMPLE_SUGGESTIONS = [
  { id: "nature", title: "자연물 탐색", text: "바깥놀이를 하며 자연물의 색과 모양을 살펴봤어요." },
  { id: "together", title: "친구와 함께", text: "친구들과 생각을 나누고 함께 놀이를 이어 갔어요." },
  { id: "movement", title: "신체 활동", text: "몸을 움직이며 규칙을 지키는 즐거움을 경험했어요." },
];

export function PhotoSuggestions({ cid, date, onApply }: { cid: string; date: string; onApply: (text: string) => void }) {
  const [photos] = useNotePhotoSelection(cid, date);
  const [selected, setSelected] = useState<string[]>([]);
  const toggle = (id: string) => setSelected((current) => (current.includes(id) ? current.filter((item) => item !== id) : [...current, id]));
  const apply = () => {
    const text = EXAMPLE_SUGGESTIONS.filter((item) => selected.includes(item.id)).map((item) => item.text).join(" ");
    if (text) onApply(text);
  };

  return (
    <section className="mt-5" aria-label="사진에서 찾은 활동 제안">
      <div className="mb-2 flex items-center justify-between px-1 text-footnote font-semibold text-ink2">
        <span>2. 사진에서 찾은 활동 제안</span>
        <span className="rounded-full bg-fill px-2 py-0.5 text-caption font-bold text-ink2">API 연결 요청</span>
      </div>
      {!photos.loaded ? (
        <div className="flex items-center gap-3 rounded-lg border border-dashed border-line bg-card p-4">
          <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-tint text-accent-ink"><Icon name="photo" className="size-5" /></span>
          <div>
            <b className="text-callout">사진을 먼저 정리해 주세요</b>
            <p className="mt-0.5 text-footnote leading-relaxed text-ink2">사진 없이 알림장을 쓰는 날에는 아래에서 직접 입력할 수 있어요.</p>
          </div>
        </div>
      ) : (
        <div className="rounded-lg border border-dashed border-line bg-card p-4">
          <div className="flex items-start gap-3">
            <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-tint text-accent-ink"><Icon name="ai" className="size-5" /></span>
            <div className="min-w-0 flex-1">
              <b className="text-callout">사진 장면을 바탕으로 이렇게 제안해요</b>
              <p className="mt-0.5 text-footnote leading-relaxed text-ink2">아래 문장은 화면 확인용 예시예요. 실제 연결 뒤에는 사진 AI가 찾은 후보가 표시돼요.</p>
            </div>
          </div>
          <ul className="mt-3 grid gap-2">
            {EXAMPLE_SUGGESTIONS.map((item) => {
              const on = selected.includes(item.id);
              return (
                <li key={item.id}>
                  <button
                    type="button"
                    aria-pressed={on}
                    onClick={() => toggle(item.id)}
                    className={`flex w-full items-start gap-3 rounded-md border p-3 text-left transition-[transform,border-color,background-color] duration-150 active:scale-[.98] ${on ? "border-accent bg-tint" : "border-line bg-g"}`}
                  >
                    <span className={`mt-0.5 grid size-5 shrink-0 place-items-center rounded-full border ${on ? "border-accent bg-accent text-on-accent" : "border-line bg-card text-transparent"}`}><Icon name="check" className="size-3.5" /></span>
                    <span>
                      <b className="block text-footnote text-ink">{item.title}</b>
                      <span className="mt-0.5 block text-footnote leading-relaxed text-ink2">{item.text}</span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
          <div className="mt-3">
            <Button variant="tinted" disabled={selected.length === 0} onClick={apply}>선택한 제안을 반 활동 초안에 넣기</Button>
          </div>
        </div>
      )}
    </section>
  );
}
