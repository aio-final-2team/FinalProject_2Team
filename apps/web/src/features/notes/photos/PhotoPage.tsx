import { useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import { useSession } from "@/app/session";
import { useClassPhotos, type ClassPhoto } from "@/api/classPhotos";
import { useChildren, useNotes } from "@/api/notes";
import { ScreenTop } from "@/components/ScreenTop";
import { AiLine } from "@/components/AiNote";
import { AddPhotoTile, InlineAction } from "../compose/ui";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Dock, PrimaryButton, SubButton } from "@/components/Dock";
import { Icon } from "@/components/Icon";
import { Sheet } from "@/components/Sheet";
import { useToast } from "@/components/Toast";
import { todayKST } from "@/domain/notes";
import { FaceSheet } from "../compose/FaceSheet";

const MAX_FILES = 20;
const TYPES = ["image/jpeg", "image/png", "image/webp"];
const FIELD = "h-11 w-full rounded-md border-[1.5px] border-line bg-card px-3 text-callout outline-none focus:border-accent";

/**
 * 활동 사진(12/04): 오늘 올린 사진을 모아 두는 곳. 알림장에 쓰고, 사진 속 아이 가정에 따로 보낸다(서버 #422). 보낸 사진도 그대로 남는다.
 * 사진을 누르면 크게 보고 아이를 바꾸고, 모서리 동그라미로 보낼 사진을 고른다.
 * 보내기 전에 어느 가정에 몇 장 가는지 시트로 한 번 더 보여 준다(보낸 뒤에는 되돌릴 수 없다).
 * 알림장 대표 사진과는 다른 일이다(대표 사진은 알림장 만들기에서 고른다).
 */
export function PhotoPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const fromNotes = params.get("return") === "notes";
  const { user } = useSession();
  const cid = user!.classroom_ids[0];
  const date = todayKST();
  const toast = useToast();
  const { day, upload, assign, publish } = useClassPhotos(cid, date);
  const kids = useChildren(cid).data ?? [];
  const [chosen, setChosen] = useState<string[]>([]);
  /* 가정에 보내기는 고르기 모드에서만(12/07 성주): 평소엔 모아 둔 사진만, [가정에 보내기]를 누르면 동그라미·모두 고르기가 나온다 */
  /* 발송 완료 화면의 [아이 사진 따로 보내기](?send=1)로 오면 바로 고르기 모드 */
  const [selecting, setSelecting] = useState(() => params.get("send") === "1");
  const stopSelecting = () => { setSelecting(false); setChosen([]); };
  const [view, setView] = useState<string | null>(null);
  const [faces, setFaces] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [publishChecked, setPublishChecked] = useState(false);
  const [msg, setMsg] = useState("");
  const [size, setSize] = useState<[number, number] | null>(null);
  const busy = useRef(false);

  const items = (day.data?.items ?? []).filter((p) => p.status !== "removed");
  const review = day.data?.review ?? [];
  const reviewPhotos = new Set(review.map((r) => r.photo_id));
  /* 보낼 수 있는 사진: 정리 끝 + 확인할 얼굴 없음. 흐린 사진·확인 안 된 얼굴은 서버가 막지 않아 화면에서 뺀다(12/07 B안 보완 3) */
  const eligible = (p: ClassPhoto) => p.status === "ready" && !reviewPhotos.has(p.id);
  const ready = items.filter(eligible);
  /* 오늘 알림장을 모두 보냈는지: 보낸 뒤에는 아래 버튼이 [아이 사진 따로 보내기](B안 보완 4) */
  const todayNotes = useNotes(cid, date).data ?? [];
  const notesSent = todayNotes.length > 0 && todayNotes.every((n) => n.status === "sent");
  const sent = items.filter((p) => p.status === "published");
  /* 사진 정리가 아이별로 나눈 결과(서버 children). 분류된 아이 수만 말한다 */
  const sorted = (day.data?.children ?? []).filter((c) => c.photo_ids.length).length;
  const name = (id: string | null) => kids.find((k) => k.id === id)?.display_name;
  const namesOf = (p: ClassPhoto) => [...new Set(p.faces.map((f) => name(f.child_id)).filter(Boolean))] as string[];
  const viewing = items.find((p) => p.id === view);

  /* 보내기 확인: 고른 사진에 얼굴이 붙은 아이별 장수 */
  const picked = items.filter((p) => chosen.includes(p.id));
  const perChild = new Map<string, number>();
  picked.forEach((p) => new Set(p.faces.map((f) => f.child_id).filter(Boolean) as string[]).forEach((id) => perChild.set(id, (perChild.get(id) ?? 0) + 1)));
  const noKid = picked.filter((p) => !p.faces.some((f) => f.child_id)).length;
  const unsure = picked.filter((p) => reviewPhotos.has(p.id)).length;

  const toggle = (id: string) => setChosen((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]));
  const closeConfirm = () => {
    setConfirm(false);
    setPublishChecked(false);
  };
  const choose = (files: File[]) => {
    if (!files.length) return;
    if (files.length > MAX_FILES || files.some((f) => f.size > 5 * 1024 * 1024 || !TYPES.includes(f.type))) {
      setMsg("JPEG·PNG·WebP 사진을 20장까지, 한 장에 5MB 이하로 골라 주세요.");
      return;
    }
    setMsg("");
    upload.mutate(files, { onError: (e) => setMsg(e instanceof ApiError ? e.message : "사진을 올리지 못했어요. 다시 시도해 주세요.") });
  };
  const send = () => {
    if (busy.current || !chosen.length || !publishChecked) return;
    busy.current = true;
    publish.mutate(chosen, {
      onSuccess: () => {
        toast({ kind: "ok", title: `${chosen.length}장을 가정에 보냈어요`, sub: "사진에 나온 아이의 가정에서 볼 수 있어요" });
        stopSelecting();
        closeConfirm();
      },
      onError: (e) => toast({ kind: "error", title: "보내지 못했어요", sub: e instanceof ApiError ? e.message : "잠시 뒤 다시 눌러 주세요" }),
      onSettled: () => { busy.current = false; },
    });
  };
  const fileInput = (
    <input aria-label="사진 올리기" type="file" accept="image/jpeg,image/png,image/webp" multiple disabled={upload.isPending} className="sr-only" onChange={(e) => { const f = Array.from(e.target.files ?? []); e.target.value = ""; choose(f); }} />
  );

  const tile = (p: ClassPhoto, selectable: boolean) => {
    const on = chosen.includes(p.id);
    const who = namesOf(p);
    return (
      <li key={p.id} className="relative">
        <button type="button" onClick={() => { if (selecting && selectable && eligible(p)) toggle(p.id); else { setView(p.id); setSize(null); } }} aria-label={`사진 크게 보기${who.length ? `, ${who.join(", ")}` : ""}`} className={`relative block aspect-square w-full overflow-hidden rounded-xl active:opacity-90 ${on ? "ring-[3px] ring-accent ring-inset" : ""} ${reviewPhotos.has(p.id) ? "outline outline-2 -outline-offset-2 outline-lav" : ""}`}>
          <AuthPhoto photo={p} alt="" className={`size-full ${p.status === "blurry" ? "grayscale" : ""} ${!selectable || (selecting && !eligible(p)) ? "opacity-50" : ""}`} />
          {p.status === "processing" && <span className="absolute inset-0 grid place-items-center bg-ink/45 text-caption font-bold text-card">정리 중</span>}
          {(who.length > 0 || p.status === "blurry" || !selectable || reviewPhotos.has(p.id)) && (
            <span className={`absolute bottom-1 left-1 max-w-[calc(100%-8px)] truncate rounded-full px-1.5 py-0.5 text-caption font-bold text-card ${selectable && p.status !== "blurry" && reviewPhotos.has(p.id) ? "bg-lav" : "bg-ink/75"}`}>
              {!selectable ? "가정에 보냄" : p.status === "blurry" ? "흐림" : reviewPhotos.has(p.id) ? "확인 필요" : who.length > 2 ? `${who.slice(0, 2).join("·")} 외 ${who.length - 2}` : who.join("·")}
            </span>
          )}
        </button>
        {selecting && selectable && eligible(p) && (
          <button type="button" onClick={() => toggle(p.id)} aria-pressed={on} aria-label={on ? "보낼 사진에서 빼기" : "보낼 사진으로 고르기"} className="absolute right-0 top-0 grid size-11 place-items-center">
            <span className={`grid size-6 place-items-center rounded-full border-2 ${on ? "border-accent bg-accent text-on-accent" : "border-card bg-ink/25"}`}>{on && <Icon name="check" className="size-3.5" />}</span>
          </button>
        )}
      </li>
    );
  };

  return (
    <div className="mx-auto max-w-[680px] px-4 pb-40 lg:pb-10">
      <ScreenTop title="활동 사진" back={{ to: fromNotes ? "/teacher/notes" : "/teacher/home", label: fromNotes ? "알림장으로" : "홈" }} />
      {/* 활동 사진과 알림장·아이 사진 보내기의 관계(12/07 성주: 사용자가 이해하도록 정확히) */}
      {notesSent ? (
        /* 알림장을 보낸 뒤: 지금 상태와 할 일(12/07 성주 문구) */
        <p role="status" className="mt-2 flex items-center gap-1.5 rounded-md bg-tint px-3 py-2 text-footnote font-semibold text-accent-ink"><Icon name="check" className="size-4 shrink-0" />알림장 발송이 완료되었어요. 가정에 보낼 사진을 선택해 주세요.</p>
      ) : (
        <p className="mt-1 text-footnote text-ink2 text-pretty">올린 사진은 알림장을 만들 때 가져와요. 아이 확인은 나중에 아이 사진을 그 아이 가정에 보낼 때 쓰여요.</p>
      )}


      {day.isError ? (
        <div role="alert" className="mt-4 grid gap-2 rounded-2xl border-[1.5px] border-dashed border-line bg-card p-4 text-footnote text-ink2">
          사진을 불러오지 못했어요.
          <SubButton tone="tint" small className="w-fit" onClick={() => void day.refetch()}>다시 불러오기</SubButton>
        </div>
      ) : items.length === 0 && !day.isLoading ? (
        <label className="mt-4 block cursor-pointer rounded-2xl border-2 border-dashed border-line bg-card px-4 py-8 text-center text-footnote text-ink2 active:scale-[.99]">
          <Icon name="photo" className="mx-auto mb-1 size-7 text-accent" />
          <b className="block text-callout text-ink">{upload.isPending ? "올리는 중이에요" : "오늘 사진 올리기 · 최대 20장"}</b>
          올리면 AI가 사진 속 아이를 찾아 나눠 둬요
          {fileInput}
        </label>
      ) : (
        <>
          <div className="mb-2.5 mt-5 flex items-end justify-between gap-2 px-1">
            {selecting ? (
              <h2 className="font-display text-[18px] font-bold">보낼 사진 고르기</h2>
            ) : (
              <h2 className="font-display text-[18px] font-bold">오늘 올린 사진 <span className="tabular-nums text-ink2">{items.length}</span></h2>
            )}
            {selecting && ready.length > 0 && (
              <button type="button" onClick={() => setChosen(chosen.length === ready.length ? [] : ready.map((p) => p.id))} className="-my-1 inline-flex min-h-11 items-center px-1 text-footnote font-semibold text-accent-ink active:opacity-70">
                {chosen.length === ready.length ? "모두 풀기" : "모두 고르기"}
              </button>
            )}
          </div>
          <ul className="grid grid-cols-3 gap-1.5">{day.isLoading && !items.length && Array.from({ length: 6 }, (_, i) => <li key={i} aria-hidden className="skel aspect-square rounded-xl" />)}{items.map((p) => tile(p, p.status !== "published"))}{upload.isPending && <li aria-busy className="skel aspect-square rounded-xl" />}{!selecting && <AddPhotoTile input={fileInput} busy={upload.isPending} />}</ul>
          {/* 사진 정리 AI 줄 + 확인할 곳을 문장 바로 뒤에(12/07 성주) */}
          {sorted > 0 && <AiLine who="사진 정리 AI" tone="page" className="mt-3" action={review.length > 0 ? <InlineAction onClick={() => setFaces(true)}>확인할 얼굴 {review.length} ›</InlineAction> : undefined}>사진 속 아이 {sorted}명을 분류했어요. 선생님이 확인해 주세요.</AiLine>}
          <div className="mt-1 flex flex-wrap items-center gap-x-4">
            {sent.length > 0 && <Chip tone="ok">가정에 보낸 사진 {sent.length}장</Chip>}
            {review.length > 0 && sorted === 0 && <Chip tone="lav" onClick={() => setFaces(true)}>확인할 얼굴 {review.length} ›</Chip>}
          </div>
          

        </>
      )}
      {msg && <p role="alert" className="mt-3 text-footnote font-medium text-danger">{msg}</p>}

      {items.length > 0 && (
        fromNotes ? (
          <Dock>
            <PrimaryButton onClick={() => navigate("/teacher/notes")}>알림장으로 돌아가기</PrimaryButton>
          </Dock>
        ) : selecting ? (
          <Dock reason={chosen.length ? undefined : "가정에 보낼 사진을 골라 주세요"}>
            <div className="grid grid-cols-[1fr_2fr] gap-2">
              <SubButton tone="gray" className="h-[52px]" onClick={stopSelecting}>취소</SubButton>
              <PrimaryButton disabled={!chosen.length || publish.isPending} onClick={() => { setPublishChecked(false); setConfirm(true); }}>
                {chosen.length ? `${chosen.length}장 가정에 보내기` : "가정에 보내기"}
              </PrimaryButton>
            </div>
          </Dock>
        ) : (
          <Dock>
            {/* 알림장 보내기 전에는 아이 확인 뒤 알림장으로, 보낸 뒤에는 아이 사진 따로 보내기(12/07 B안 + 보완 4) */}
            {notesSent ? (
              <PrimaryButton disabled={!ready.length} onClick={() => setSelecting(true)}>아이 사진 따로 보내기</PrimaryButton>
            ) : (
              <PrimaryButton onClick={() => navigate("/teacher/notes")}>알림장으로</PrimaryButton>
            )}
          </Dock>
        )
      )}

      {/* 크게 보기: 누가 나왔는지 보고 바꾼다 */}
      <Sheet full open={!!viewing} onClose={() => setView(null)} title="사진 크게 보기">
        {viewing && (
          <>
            <div className="relative overflow-hidden rounded-2xl bg-g">
              <AuthPhoto photo={viewing} alt="오늘 올린 사진" fit="contain" className="max-h-[62dvh] w-full" onSize={(w, h) => setSize([w, h])} />
              {size && viewing.faces.map((f, i) => (
                <span key={f.id} aria-hidden className={`pointer-events-none absolute border-[3px] ${f.decision === "ambiguous" ? "border-lav" : "border-accent"}`} style={{ left: `${(f.box[0] / size[0]) * 100}%`, top: `${(f.box[1] / size[1]) * 100}%`, width: `${((f.box[2] - f.box[0]) / size[0]) * 100}%`, height: `${((f.box[3] - f.box[1]) / size[1]) * 100}%` }}>
                  <b className="absolute -left-[3px] -top-6 rounded-md bg-accent px-1.5 text-caption text-on-accent">{i + 1}</b>
                </span>
              ))}
            </div>
            {viewing.faces.length === 0 ? (
              <p className="text-footnote text-ink2">{viewing.status === "processing" ? "아이별로 정리하고 있어요." : "사진 속 아이를 찾지 못했어요. 아이가 정해지지 않은 사진은 어느 가정에도 보내지 않아요."}</p>
            ) : (
              <ul className="grid gap-2" aria-label="사진 속 아이">
                {viewing.faces.map((f, i) => (
                  <li key={f.id} className="grid grid-cols-[auto_1fr] items-center gap-2">
                    <span className="grid size-7 place-items-center rounded-md bg-tint text-caption font-bold text-accent-ink">{i + 1}</span>
                    <select aria-label={`얼굴 ${i + 1} 아이`} value={f.child_id ?? ""} disabled={assign.isPending} className={FIELD} onChange={(e) => assign.mutate({ photo: viewing.id, face: f.id, child: e.target.value || null }, { onError: (err) => toast({ kind: "error", title: "아이를 바꾸지 못했어요", sub: err instanceof ApiError ? err.message : "다시 시도해 주세요" }) })}>
                      <option value="">{f.decision === "ambiguous" ? "누구인지 확인해 주세요" : "모르는 얼굴"}</option>
                      {kids.map((k) => {
                        const pc = f.candidates.find((c) => c.child_id === k.id)?.percent;
                        return <option key={k.id} value={k.id}>{k.display_name}{pc ? ` · ${pc}%` : ""}</option>;
                      })}
                    </select>
                  </li>
                ))}
              </ul>
            )}
            {selecting && eligible(viewing) && (
              <SubButton tone={chosen.includes(viewing.id) ? "gray" : "tint"} className="h-11 w-full" onClick={() => toggle(viewing.id)}>
                {chosen.includes(viewing.id) ? "보낼 사진에서 빼기" : "보낼 사진으로 고르기"}
              </SubButton>
            )}
          </>
        )}
      </Sheet>

      {/* 보내기 확인: 어느 가정에 몇 장 가는지 */}
      <Sheet open={confirm} onClose={closeConfirm} title={`${chosen.length}장을 가정에 보낼까요?`}>
        <p className="text-footnote text-ink2">사진은 사진에 나온 아이의 가정에서만 볼 수 있어요. 보낸 뒤에는 되돌릴 수 없어요.</p>
        {perChild.size > 0 && (
          <ul className="flex max-h-40 flex-wrap gap-1.5 overflow-auto" aria-label="받는 가정">
            {[...perChild.entries()].map(([id, n]) => (
              <li key={id} className="rounded-full bg-g px-2.5 py-1 text-footnote"><b>{name(id) ?? "아이"}</b> <span className="text-ink2">{n}장</span></li>
            ))}
          </ul>
        )}
        {(noKid > 0 || unsure > 0) && (
          <p className="rounded-xl bg-lav-tint px-3 py-2 text-footnote">
            {noKid > 0 && <>아이가 정해지지 않은 사진 {noKid}장은 어느 가정에도 가지 않아요. </>}
            {unsure > 0 && <>확인할 얼굴이 남은 사진 {unsure}장은 확인된 아이의 가정에만 가요.</>}
          </p>
        )}
        <label className="flex items-start gap-2 rounded-xl bg-fill px-3 py-2.5 text-footnote font-semibold text-ink">
          <input type="checkbox" checked={publishChecked} onChange={(e) => setPublishChecked(e.target.checked)} className="mt-0.5 size-5 shrink-0 accent-[var(--accent)]" />
          <span>사진 속 아이와 받는 가정을 확인했어요.</span>
        </label>
        <div className="grid grid-cols-[1fr_2fr] gap-2">
          <SubButton tone="gray" className="h-[52px]" onClick={closeConfirm}>닫기</SubButton>
          <PrimaryButton disabled={!publishChecked || publish.isPending} loading={publish.isPending} onClick={send}>{chosen.length}장 보내기</PrimaryButton>
        </div>
      </Sheet>

      <FaceSheet cid={cid} date={date} open={faces} onClose={() => setFaces(false)} />
    </div>
  );
}

/** 상태 한 마디: 알약 없이 색 글자만(7.2), 누를 수 있으면 파란 글자 버튼(높이 44) (12/07 통일) */
function Chip({ children, tone = "gray", onClick }: { children: React.ReactNode; tone?: "gray" | "ok" | "lav"; onClick?: () => void }) {
  const cls = onClick ? "text-accent-ink" : tone === "ok" ? "text-ok" : "text-ink2";
  const base = `inline-flex min-h-11 items-center text-footnote font-semibold ${cls}`;
  return onClick ? <button type="button" onClick={onClick} className={`${base} active:scale-[.97]`}>{children}</button> : <span className={base}>{children}</span>;
}
