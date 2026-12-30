import { Link } from "react-router";
import { ApiError } from "@/api/client";
import { allergyConfirmLabel, useConfirmMemory } from "@/api/memory";
import type { RequestDetail } from "@/api/requests";

type Props = {
  items: NonNullable<RequestDetail["memory_candidates"]>;
  allergyCheck?: RequestDetail["allergy_check"];
  onSay: (text: string, error?: boolean) => void;
};

/** 요청 상세의 돌봄 메모 확인(서버 #377 memory_candidates)과 알레르기 누락 확인 안내. 보호자가 확인하기 전에는 AI가 어디에도 쓰지 않는다 */
export function MemoryCandidates({ items, allergyCheck, onSay }: Props) {
  const confirm = useConfirmMemory();
  if (!items.length && !allergyCheck) return null;
  const decide = (c: Props["items"][number], decision: "remember" | "discard") =>
    confirm.mutate({ id: c.id, decision }, {
      onSuccess: () => onSay(decision === "remember"
        ? (c.clear_allergy ? "등록된 알레르기를 지웠어요." : "기억해 둘게요. 담임 선생님도 볼 수 있어요.")
        : (c.clear_allergy ? "기존 알레르기를 그대로 두었어요." : "기억하지 않고 지웠어요.")),
      onError: (e) => onSay(
        e instanceof ApiError && e.status === 409
          ? "그사이 알레르기 정보가 바뀌었어요. 알레르기 목록에서 확인해 주세요."
          : "처리하지 못했어요. 연결을 확인하고 다시 눌러 주세요.",
        true,
      ),
    });
  return (
    <>
      {allergyCheck && (
        <section className="mt-4 rounded-lg bg-lav-tint p-4" aria-label="알레르기 확인 필요">
          <h2 className="text-callout font-bold">알레르기 내용을 확인해 주세요</h2>
          <div className="mt-2 rounded-md bg-card p-3">
            <b className="block text-caption font-bold text-accent-ink">{allergyCheck.child_name} · 알레르기</b>
            <p className="mt-0.5 break-keep text-callout text-ink">{allergyCheck.message}</p>
            {allergyCheck.existing_items.length > 0 && (
              <p className="mt-1 text-caption text-ink2">지금 등록된 알레르기: {allergyCheck.existing_items.join(", ")}</p>
            )}
            <div className="mt-3">
              <Link to="/parent/memory#allergy" className="inline-flex h-10 items-center rounded-md bg-brand-fill px-4 text-footnote font-semibold text-on-brand active:scale-[.97]">
                알레르기 확인하고 고치기
              </Link>
            </div>
          </div>
        </section>
      )}
      {items.length > 0 && (
        <section className="mt-4 rounded-lg bg-lav-tint p-4" aria-label="기억해 둘까요?">
          <h2 className="text-callout font-bold">이 내용을 기억해 둘까요?</h2>
          <p className="mt-1 text-footnote text-ink2">기억하면 담임 선생님이 돌봄 메모에서 볼 수 있어요. 못 먹는 음식이면 그날 급식에 들었는지도 살펴요. 기억하지 않으면 바로 지워요.</p>
          <ul className="mt-3 grid gap-3">
            {items.map((c) => {
              const isAllergy = c.category === "알레르기";
              return (
                <li key={c.id} className="rounded-md bg-card p-3">
                  <b className="block text-caption font-bold text-accent-ink">
                    {c.category ? `${c.child_name} · ${c.category}` : c.child_name}
                  </b>
                  <span className="block break-keep text-callout">{c.content}</span>
                  {isAllergy && !!c.existing_items?.length && (
                    <span className="mt-1 block text-caption text-ink2">기존 알레르기: {c.existing_items.join(", ")}</span>
                  )}
                  {isAllergy && !!c.removed_items?.length && (
                    <span className="mt-0.5 block text-caption font-semibold text-danger">빠지는 항목: {c.removed_items.join(", ")}</span>
                  )}
                  <span className="mt-2 flex flex-wrap items-center gap-2">
                    <button type="button" disabled={confirm.isPending} onClick={() => decide(c, "remember")} className="h-10 rounded-md bg-brand-fill px-4 text-footnote font-semibold text-on-brand active:scale-[.97] disabled:opacity-50">
                      {allergyConfirmLabel(!!c.clear_allergy, c.removed_items ?? [])}
                    </button>
                    <button type="button" disabled={confirm.isPending} onClick={() => decide(c, "discard")} className="h-10 rounded-md bg-fill px-4 text-footnote font-semibold text-ink active:scale-[.97] disabled:opacity-50">
                      {c.clear_allergy ? "그대로 두기" : "기억하지 않기"}
                    </button>
                    {isAllergy && (
                      <Link to="/parent/memory#allergy" className="inline-flex h-10 items-center px-2 text-footnote font-semibold text-accent-ink">
                        직접 고치기
                      </Link>
                    )}
                  </span>
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </>
  );
}
