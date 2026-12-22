import { AGENT } from "@/domain/agentNames";
import { useEffect, useState } from "react";
import { ApiError } from "@/api/client";
import { useClassPhotos } from "@/api/classPhotos";
import { useChildren } from "@/api/notes";
import { AuthPhoto } from "@/components/AuthPhoto";
import { PrimaryButton, SubButton } from "@/components/Dock";
import { Sheet } from "@/components/Sheet";

const FIELD = "h-11 w-full rounded-md border-[1.5px] border-line bg-card px-3 text-callout outline-none focus:border-accent";

/** 누구인지 애매한 얼굴을 하나씩 확인하는 시트 (시안 4-A). 알림장 화면 위에서 처리하고 바로 돌아온다 */
/** 서버가 409로 이유를 알려 줄 때(예: 이 사진에 이미 붙은 아이) details.problem의 구체적인 문구를 쓴다 */
const problemOf = (e: ApiError) => {
  const p = (e.details as { problem?: unknown } | undefined)?.problem;
  return typeof p === "string" && p.trim() ? p : undefined;
};

export function FaceSheet({ cid, date, open, onClose }: { cid: string; date: string; open: boolean; onClose: () => void }) {
  const { day, assign } = useClassPhotos(cid, date);
  const kids = useChildren(cid).data ?? [];
  const review = day.data?.review ?? [];
  const face = review[0];
  const photo = face ? day.data?.items.find((p) => p.id === face.photo_id) : undefined;
  const [size, setSize] = useState<[number, number] | null>(null);
  const [err, setErr] = useState("");
  const name = (id: string) => kids.find((k) => k.id === id)?.display_name ?? "이 아이";
  const top = face?.candidates?.[0];

  /* 확인할 얼굴이 다 없어지면 시트를 닫는다 */
  useEffect(() => {
    if (open && day.data && review.length === 0) onClose();
  }, [open, day.data, review.length, onClose]);
  useEffect(() => setSize(null), [face?.photo_id]);

  const decide = (child: string | null) => {
    if (!face || assign.isPending) return;
    setErr("");
    assign.mutate({ photo: face.photo_id, face: face.id, child }, { onError: (e) => setErr(e instanceof ApiError ? problemOf(e) ?? e.message : "아이를 정하지 못했어요. 다시 눌러 주세요.") });
  };

  return (
    <Sheet open={open && !!face} onClose={onClose} title="누구인지 확인해 주세요">
      {face && photo && (
        <>
          <p className="-mt-1 text-footnote text-ink2">남은 얼굴 {review.length}개 · 후보는 우리 반 아이만 나와요.</p>
          {/* 얼굴 상자는 이 칸 기준 %라서 칸을 사진이 그려진 크기에 딱 맞춘다(세로 사진 옆 여백에 상자가 밀리지 않게) */}
          <div className="relative mx-auto w-fit max-w-full overflow-hidden rounded-2xl">
            <AuthPhoto photo={photo} alt="확인할 얼굴이 있는 사진" fit="contain" className="block h-auto max-h-[280px] w-auto max-w-full" onSize={(w, h) => setSize([w, h])} />
            {size && (
              <span
                aria-hidden
                className="pointer-events-none absolute border-[3px] border-accent"
                style={{ left: `${(face.box[0] / size[0]) * 100}%`, top: `${(face.box[1] / size[1]) * 100}%`, width: `${((face.box[2] - face.box[0]) / size[0]) * 100}%`, height: `${((face.box[3] - face.box[1]) / size[1]) * 100}%` }}
              />
            )}
          </div>
          {face.candidates.length > 0 && (
            <ul className="flex flex-wrap gap-1.5" aria-label={`${AGENT.photo}가 찾은 후보`}>
              {face.candidates.slice(0, 3).map((c, i) => (
                <li key={c.child_id} className={`rounded-full px-2.5 py-1 text-footnote font-semibold ${i === 0 ? "bg-tint text-accent-ink" : "bg-fill text-ink2"}`}>
                  {name(c.child_id)} {c.percent}%
                </li>
              ))}
            </ul>
          )}
          {err && (
            <p role="alert" className="text-footnote font-medium text-danger">
              {err}
            </p>
          )}
          {top ? (
            <PrimaryButton loading={assign.isPending} onClick={() => decide(top.child_id)}>
              {name(top.child_id)} 맞아요
            </PrimaryButton>
          ) : null}
          <select aria-label="다른 아이로 정하기" value="" disabled={assign.isPending} className={FIELD} onChange={(e) => e.target.value && decide(e.target.value)}>
            <option value="">다른 아이</option>
            {kids.map((k) => (
              <option key={k.id} value={k.id}>
                {k.display_name}
              </option>
            ))}
          </select>
          <SubButton tone="gray" className="h-11 w-full" disabled={assign.isPending} onClick={() => decide(null)}>
            모르는 얼굴로 둘게요
          </SubButton>
        </>
      )}
    </Sheet>
  );
}
