import { AGENT } from "@/domain/agentNames";
import { useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { ApiError } from "@/api/client";
import { useSession } from "@/app/session";
import { useClassPhotos, type ClassPhoto } from "@/api/classPhotos";
import { useChildren, useNotes } from "@/api/notes";
import { ScreenTop } from "@/components/ScreenTop";
import { CheckLine } from "@/components/AiNote";
import { AddPhotoTile, InlineAction } from "../compose/ui";
import { PhotoProcessing } from "@/components/PhotoProcessing";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Dock, PrimaryButton, SubButton, BackRow } from "@/components/Dock";
import { Icon } from "@/components/Icon";
import { Sheet } from "@/components/Sheet";
import { useToast } from "@/components/Toast";
import { todayKST } from "@/domain/notes";
import { photoDate } from "./photoDate";
import { uploadError } from "./uploadError";
import { FaceSheet } from "../compose/FaceSheet";

const MAX_FILES = 20;
const TYPES = ["image/jpeg", "image/png", "image/webp"];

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
  const date = photoDate(params.get("date"), todayKST());
  const toast = useToast();
  const { day, upload, assign, publish } = useClassPhotos(cid, date);
  const kids = useChildren(cid).data ?? [];
  const [chosen, setChosen] = useState<string[]>([]);
  /* 가정에 보내기는 고르기 모드에서만(12/07 성주): 평소엔 모아 둔 사진만, [가정에 보내기]를 누르면 동그라미·모두 고르기가 나온다 */
  /* 발송 완료 화면의 [아이 사진 따로 보내기](?send=1)로 오면 바로 고르기 모드 */
  const [selecting, setSelecting] = useState(() => params.get("send") === "1");
  const stopSelecting = () => { setSelecting(false); setChosen([]); };
  /* 12/08 제안 A: 단계 탭(1 사진 올리기 · 2 아이 확인 · 3 가정에 보내기). 3은 고르기 모드이고 알림장을 보낸 뒤에만 열린다(B안) */
  const [tab, setTab] = useState<"upload" | "faces">(() => params.get("tab") === "faces" ? "faces" : "upload");
  const [view, setView] = useState<string | null>(null);
  const [faces, setFaces] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [publishChecked, setPublishChecked] = useState(false);
  const [blocked, setBlocked] = useState<{ photo_id: string; face_id: string }[]>([]);
  const [msg, setMsg] = useState("");
  const [size, setSize] = useState<[number, number] | null>(null);
  const busy = useRef(false);

  const items = (day.data?.items ?? []).filter((p) => p.status !== "removed");
  const review = day.data?.review ?? [];
  const reviewPhotos = new Set([...review.map((r) => r.photo_id), ...blocked.map((r) => r.photo_id)]);
  /* 흐린 사진은 화면에서 빼고(12/07 B안 보완 3), 확인 안 된 얼굴이 남은 사진은 서버도 공개를 막는다(12/21) */
  /* 보낼 수 있는 사진: 정리 끝 · 확인할 얼굴 없음 · 받는 아이가 한 명 이상(아무 가정에도 안 가는 사진은 막는다, 12/08) */
  const eligible = (p: ClassPhoto) => p.status === "ready" && !reviewPhotos.has(p.id) && (p.faces.some((f) => f.child_id) || (day.data?.children ?? []).some((c) => c.photo_ids.includes(p.id)));
  const ready = items.filter(eligible);
  const excluded = items.filter((p) => !eligible(p));
  const whyOut = (p: ClassPhoto) => p.status === "published" ? "보냄" : p.status === "processing" ? "정리 중" : p.status === "failed" ? "정리 못함" : p.status === "blurry" ? "흐림" : reviewPhotos.has(p.id) ? "확인 필요" : "받는 아이 없음";
  /* 오늘 알림장을 모두 보냈는지: 보낸 뒤에는 아래 버튼이 [아이 사진 따로 보내기](B안 보완 4) */
  const todayNotes = useNotes(cid, date).data ?? [];
  const notesSent = todayNotes.length > 0 && todayNotes.every((n) => n.status === "sent");
  const sent = items.filter((p) => p.status === "published");
  /* 사진 정리가 아이별로 나눈 결과(서버 children). 분류된 아이 수만 말한다 */
  const sorted = (day.data?.children ?? []).filter((c) => c.photo_ids.length).length;
  const processing = items.filter((p) => p.status === "processing").length;
  const blurryCount = items.filter((p) => p.status === "blurry").length;
  const failedCount = items.filter((p) => p.status === "failed").length;
  const name = (id: string | null) => kids.find((k) => k.id === id)?.display_name;
  const reviewIds = new Set([...review.map((r) => r.id), ...blocked.map((r) => r.face_id)]);
  const openReview = () => {
    if (blocked[0]) { setView(blocked[0].photo_id); setChanging(blocked[0].face_id); }
    else setFaces(true);
  };
  const [changing, setChanging] = useState<string | null>(null);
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
    if (files.length > MAX_FILES || files.some((f) => !TYPES.includes(f.type))) {
      setMsg("JPEG·PNG·WebP 사진을 20장까지 골라 주세요.");
      return;
    }
    setMsg("");
    setTab("upload"); /* 아이 확인 탭에서 올려도 올리기 탭에서 정리되는 모습을 본다 */
    upload.mutate(files, { onSuccess: ({ sent, failed }) => { if (failed.length) setMsg(`${sent ? `${sent}장은 올렸어요. ` : ""}이 사진은 올리지 못했어요: ${failed.map((x) => `${x.name}${x.problem ? ` (${x.problem})` : ""}`).join(", ")}`); }, onError: (e) => setMsg(uploadError(e)) });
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
      onError: (e) => {
        if (e instanceof ApiError && e.status === 409 && e.code === "INVALID_TRANSITION") {
          const faces = (e.details as { faces?: typeof blocked } | undefined)?.faces;
          if (Array.isArray(faces) && faces.length) {
            setBlocked((rows) => [...rows.filter((r) => !faces.some((f) => f.face_id === r.face_id)), ...faces]);
            setChosen((ids) => ids.filter((id) => !faces.some((f) => f.photo_id === id)));
            closeConfirm();
          }
        }
        toast({ kind: "error", title: "보내지 못했어요", sub: e instanceof ApiError ? e.message : "잠시 뒤 다시 눌러 주세요" });
      },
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
        <button type="button" onClick={() => { if (selecting && selectable && eligible(p)) toggle(p.id); else { setView(p.id); setSize(null); } }} aria-label={`${p.status === "failed" ? "정리하지 못한 사진, " : ""}사진 크게 보기${who.length ? `, ${who.join(", ")}` : ""}`} className={`relative block aspect-square w-full overflow-hidden rounded-xl active:opacity-90 ${on ? "ring-[3px] ring-accent ring-inset" : ""} ${reviewPhotos.has(p.id) ? "outline outline-2 -outline-offset-2 outline-lav" : ""}`}>
          <AuthPhoto photo={p} alt="" className={`size-full ${p.status === "blurry" || p.status === "failed" ? "grayscale" : ""} ${!selectable || (selecting && !eligible(p)) ? "opacity-50" : ""}`}>
            {p.status === "processing" && <PhotoProcessing />}
          </AuthPhoto>
          {(who.length > 0 || p.status === "blurry" || p.status === "failed" || !selectable || reviewPhotos.has(p.id)) && (
            <span className={`absolute bottom-1 left-1 max-w-[calc(100%-8px)] truncate rounded-full px-1.5 py-0.5 text-caption font-bold text-card ${selectable && p.status !== "blurry" && reviewPhotos.has(p.id) ? "bg-lav" : "bg-ink/75"}`}>
              {!selectable ? "가정에 보냄" : p.status === "failed" ? "정리 못함" : p.status === "blurry" ? "흐림" : reviewPhotos.has(p.id) ? "확인 필요" : who.length > 2 ? `${who.slice(0, 2).join("·")} 외 ${who.length - 2}` : who.join("·")}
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
        <p role="status" className="mt-1.5 text-callout font-semibold text-ink text-pretty">알림장을 보냈어요. 이제 아이 사진을 그 아이 가정에 보낼 수 있어요.</p>
      ) : (
        /* 12/07 성주: 발표 인트로 '02 · 사진 올리기'와 같은 말 + 알림장·아이 사진 보내기와의 관계 */
        /* 12/08 성주: 위에는 알림장·아이 사진 보내기와의 관계만 굵게. '사진을 올려 주세요…'는 사진 올리기 탭의 포토 에이전트 줄로 */
        <p className="mt-1.5 text-callout font-semibold text-ink text-pretty">올린 사진은 알림장을 만들 때 가져와요. 아이 확인은 나중에 아이 사진을 그 아이 가정에 보낼 때 쓰여요.</p>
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
          올리면 {AGENT.photo}가 사진 속 아이를 찾아 나눠 둬요
          {fileInput}
        </label>
      ) : (
        <>
          {/* 12/08 성주 1-가: 밑줄 탭(글자 + 파란 막대). 3 가정에 보내기는 알림장을 보낸 뒤에만 열린다(B안) */}
          <div role="tablist" aria-label="활동 사진 단계" className="mt-4 grid grid-cols-3 border-b border-sep">
            {([
              { id: "upload", label: "사진 올리기", on: !selecting && tab === "upload", done: items.length > 0 && tab !== "upload", go: () => { stopSelecting(); setTab("upload"); } },
              { id: "faces", label: "아이 확인", on: !selecting && tab === "faces", done: review.length === 0 && processing === 0 && sorted > 0, count: review.length, go: () => { stopSelecting(); setTab("faces"); } },
              { id: "send", label: "가정에 보내기", on: selecting, locked: !notesSent, go: () => { if (notesSent) setSelecting(true); } },
            ] as const).map((t) => (
              <button key={t.id} type="button" role="tab" aria-selected={t.on} aria-disabled={"locked" in t && t.locked} onClick={t.go}
                className={`relative inline-flex min-h-11 items-center justify-center gap-1 px-1 text-footnote font-bold transition-colors duration-150 ${t.on ? "text-accent-ink" : "text-ink2"} ${"locked" in t && t.locked ? "opacity-60" : ""}`}>
                {"locked" in t && t.locked ? <Icon name="lock" className="size-3.5" /> : "done" in t && t.done && !t.on ? <Icon name="check" className="size-3.5 text-ink2" /> : null}
                {t.label}
                {"count" in t && t.count > 0 && <span className="min-w-[18px] rounded-full bg-lav px-1.5 text-caption leading-[18px] text-white tabular-nums">{t.count}</span>}
                {t.on && <span aria-hidden className="absolute inset-x-[14%] -bottom-px h-[3px] rounded-full bg-accent" />}
              </button>
            ))}
          </div>
          {/* 12/08 성주 4-가: 포토 에이전트는 탭 바로 아래 한 줄. 올리기·아이 확인 탭에서 같은 줄, 단계마다 문장이 바뀐다 */}
          {/* 12/08 성주: 포토 에이전트 줄은 단계마다 분명하게. 올리기 탭 = 올려 달라는 안내, 정리 중 = 살펴보는 중, 아이 확인 탭 = 분류 결과와 확인할 얼굴 / 모두 확인 */}
          {!selecting && (
            /* 12/18 캔버스 V2T10: 포토 에이전트 줄은 연보라 칸(온 + 포토 에이전트 + 확인할 것 한 문장) */
            <CheckLine who={AGENT.photo} motion={processing ? "scan2" : "blink"} className="mt-3"
              more={!processing && tab === "faces" && review.length > 0 ? <InlineAction onClick={() => setFaces(true)}>확인 ›</InlineAction> : undefined}>
              {processing ? "흐린 사진과 확인할 아이를 함께 살펴보고 있어요."
                : tab === "faces" && review.length > 0 ? `사진 속 아이 ${sorted}명을 분류했어요. 누구인지 확인이 필요한 얼굴 ${review.length}개만 골라 주세요.`
                : failedCount > 0 ? `정리하지 못한 사진이 ${failedCount}장 있어요. 다시 올려 주세요. 이미 올렸다면 그대로 두면 돼요.`
                : items.length > 0 && blurryCount === items.length ? "올린 사진이 모두 흐려요. 다시 올려 주세요."
                : tab === "upload" ? "사진을 올려 주세요. 흐린 사진과 확인할 아이를 함께 살펴봐요."
                : `모두 확인했어요.${blurryCount ? ` 흐린 사진 ${blurryCount}장은 알림장에서 빼요.` : ""}`}
            </CheckLine>
          )}
          {selecting ? (
            <div className="mb-2.5 mt-4 flex items-end justify-between gap-2 px-1">
              <h2 className="font-display text-[18px] font-bold">보낼 사진 고르기</h2>
              {ready.length > 0 && (
                <button type="button" onClick={() => setChosen(chosen.length === ready.length ? [] : ready.map((p) => p.id))} className="-my-1 inline-flex min-h-11 items-center px-1 text-footnote font-semibold text-accent-ink active:opacity-70">
                  {chosen.length === ready.length ? "모두 풀기" : "모두 고르기"}
                </button>
              )}
            </div>
          ) : tab === "faces" && reviewPhotos.size === 0 ? null : (
            <h2 className="mb-2.5 mt-4 px-1 font-display text-[18px] font-bold">
              {tab === "faces" ? "확인할 사진" : date === todayKST() ? "오늘 올린 사진" : `${Number(date.slice(5, 7))}월 ${Number(date.slice(8, 10))}일에 올린 사진`} <span className="tabular-nums text-ink2">{tab === "faces" ? new Set(review.map((r) => r.photo_id)).size : items.length}</span>
              {tab === "upload" && sent.length > 0 && <span className="ml-2 text-footnote font-semibold text-accent">가정에 보냄 {sent.length}</span>}
            </h2>
          )}
          <ul className="grid grid-cols-3 gap-1.5">
            {day.isLoading && !items.length && Array.from({ length: 6 }, (_, i) => <li key={i} aria-hidden className="skel aspect-square rounded-xl" />)}
            {(selecting ? ready : tab === "faces" ? items.filter((p) => reviewPhotos.has(p.id)) : items).map((p) => tile(p, p.status !== "published"))}
            {upload.isPending && <li aria-busy className="skel aspect-square rounded-xl" />}
            {/* 12/08 성주: '사진 더 올리기' 칸은 사진 올리기 탭에만(아이 확인 탭에서는 뺌) */}
            {!selecting && tab === "upload" && <AddPhotoTile input={fileInput} busy={upload.isPending} />}
          </ul>
          {/* 12/08: 가정에 보내기에는 보낼 수 있는 사진만. 나머지는 이유와 함께 따로 묶는다 */}
          {selecting && ready.length === 0 && <p className="mt-2 px-1 text-footnote text-ink2">지금 보낼 수 있는 사진이 없어요.</p>}
          {selecting && excluded.length > 0 && (
            <details className="mt-4 rounded-[22px] bg-card shadow-card">
              <summary className="flex min-h-12 cursor-pointer items-center justify-between px-3.5 text-callout font-semibold">제외된 사진 {excluded.length}장 보기<Icon name="chevR" className="size-4 text-ink2" /></summary>
              <ul className="grid grid-cols-3 gap-1.5 border-t border-sep p-3">
                {excluded.map((p) => (
                  <li key={p.id} className="relative aspect-square overflow-hidden rounded-xl">
                    <AuthPhoto photo={p} alt="" className="size-full opacity-60" />
                    <span className="absolute bottom-1 left-1 rounded-full bg-ink/80 px-1.5 py-0.5 text-caption font-bold text-card">{whyOut(p)}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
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
            {reviewIds.size > 0 && <button type="button" onClick={openReview} className="min-h-11 text-footnote font-semibold text-accent-ink">확인할 얼굴 {reviewIds.size} · 확인하기</button>}
            <BackRow onBack={() => { stopSelecting(); setTab("faces"); }}>
              <PrimaryButton disabled={!chosen.length || publish.isPending} onClick={() => { setPublishChecked(false); setConfirm(true); }}>
                {chosen.length ? `${chosen.length}장 가정에 보내기` : "가정에 보내기"}
              </PrimaryButton>
            </BackRow>
          </Dock>
        ) : (
          (() => {
            /* 12/08 성주: 활동 사진 아래 버튼은 이 자리에서 할 일만. 정리 중이면 상태, 확인할 얼굴이 있을 때만 사진 확인,
               알림장을 보낸 뒤 보낼 사진이 있을 때만 가정에 보내기. 할 일이 없으면 버튼을 두지 않는다(알림장 작성은 막지 않음) */
            const reviewCount = reviewPhotos.size;
            const next = processing > 0 ? <PrimaryButton disabled loading>사진 정리 중</PrimaryButton>
              : reviewCount > 0 ? <PrimaryButton onClick={openReview}>사진 {reviewCount}장 확인하기</PrimaryButton>
              : notesSent && ready.length > 0 ? <PrimaryButton onClick={() => setSelecting(true)}>가정에 보낼 사진 고르기</PrimaryButton>
              : null;
            if (!next) return null;
            return <Dock>{tab === "faces" ? <BackRow onBack={() => setTab("upload")}>{next}</BackRow> : next}</Dock>;
          })()
        )
      )}

      {/* 크게 보기: 누가 나왔는지 보고 바꾼다 */}
      <Sheet full open={!!viewing} onClose={() => setView(null)} title="사진 크게 보기">
        {viewing && (
          <>
            {/* 얼굴 상자는 이 칸 기준 %라서 칸을 사진이 그려진 크기에 딱 맞춘다(옆 여백·아래 잘림 없이). 아래 아이 목록이 길어도 칸이 눌리지 않게 shrink-0 */}
            <div className="relative mx-auto w-fit max-w-full shrink-0 overflow-hidden rounded-2xl bg-g">
              <AuthPhoto photo={viewing} alt="오늘 올린 사진" fit="contain" className="block h-auto max-h-[62dvh] w-auto max-w-full" onSize={(w, h) => setSize([w, h])} />
              {size && viewing.faces.map((f, i) => (
                <span key={f.id} aria-hidden className={`pointer-events-none absolute border-[3px] ${reviewIds.has(f.id) ? "border-lav" : "border-accent"}`} style={{ left: `${(f.box[0] / size[0]) * 100}%`, top: `${(f.box[1] / size[1]) * 100}%`, width: `${((f.box[2] - f.box[0]) / size[0]) * 100}%`, height: `${((f.box[3] - f.box[1]) / size[1]) * 100}%` }}>
                  <b className={`absolute -left-[3px] -top-6 rounded-md px-1.5 text-caption text-on-accent ${reviewIds.has(f.id) ? "bg-lav" : "bg-accent"}`}>{i + 1}</b>
                </span>
              ))}
            </div>
            {viewing.faces.length === 0 ? (
              <p className="text-footnote text-ink2">{viewing.status === "failed" ? "사진을 정리하지 못했어요. 같은 사진을 다시 올려 주세요." : viewing.status === "processing" ? "아이별로 정리하고 있어요." : "사진 속 아이를 찾지 못했어요. 아이가 정해지지 않은 사진은 어느 가정에도 보내지 않아요."}</p>
            ) : (
              <>
                {/* 12/08 성주 1-가: 확인할 얼굴만 보라 + 후보 버튼(누르면 바로 저장), 정해진 얼굴은 이름 + [바꾸기]. 확인 시트와 같은 방식 */}
                <ul className="grid" aria-label="사진 속 아이">
                  {viewing.faces.map((f, i) => {
                    const check = reviewIds.has(f.id);
                    const open = check || changing === f.id || !f.child_id;
                    const pick = (child: string | null) => { setChanging(null); assign.mutate({ photo: viewing.id, face: f.id, child }, { onSuccess: () => setBlocked((rows) => rows.filter((r) => r.face_id !== f.id)), onError: (er) => setMsg(er instanceof ApiError ? er.message : "아이를 정하지 못했어요. 다시 골라 주세요.") }); };
                    return (
                      <li key={f.id} className="grid gap-2 border-t border-sep py-3 first:border-t-0 first:pt-1">
                        <div className="flex items-center gap-2 text-callout font-semibold">
                          <span className={`grid size-6 shrink-0 place-items-center rounded-md text-caption font-bold text-on-accent ${check ? "bg-lav" : "bg-accent"}`}>{i + 1}</span>
                          {check ? (
                            <>누구인지 골라 주세요<span className="rounded-md bg-lav-tint px-1.5 text-caption font-bold text-lav">확인 필요</span></>
                          ) : f.child_id ? (
                            <>{name(f.child_id)}{f.decision === "auto" && <span className="text-footnote font-medium text-ink2">· {AGENT.photo}가 정했어요</span>}</>
                          ) : (
                            <span className="text-ink2">모르는 얼굴</span>
                          )}
                          {!check && f.child_id && (
                            <button type="button" onClick={() => setChanging(changing === f.id ? null : f.id)} className="-my-2 ml-auto inline-flex min-h-11 items-center px-1 text-footnote font-semibold text-accent-ink">{changing === f.id ? "그대로 두기" : "바꾸기"}</button>
                          )}
                        </div>
                        {open && (
                          <div className="flex flex-wrap gap-1.5">
                            {[...f.candidates].sort((a, b) => b.percent - a.percent).slice(0, 3).filter((c) => c.child_id !== f.child_id).map((c, k) => (
                              <button key={c.child_id} type="button" disabled={assign.isPending} onClick={() => pick(c.child_id)}
                                className={`inline-flex h-10 items-center gap-1 rounded-[10px] border-[1.5px] px-3 text-callout font-semibold active:scale-[.97] ${k === 0 && check ? "border-accent bg-tint text-accent-ink" : "border-line bg-card"}`}>
                                {name(c.child_id) ?? "아이"}<span className="text-footnote font-medium text-ink2">{c.percent}%</span>
                              </button>
                            ))}
                            <select aria-label={`얼굴 ${i + 1} 다른 아이로 정하기`} value="" disabled={assign.isPending} onChange={(e) => e.target.value && pick(e.target.value)}
                              className="h-10 rounded-[10px] border-[1.5px] border-line bg-card px-2 text-callout font-semibold">
                              <option value="">다른 아이</option>
                              {kids.map((k) => <option key={k.id} value={k.id}>{k.display_name}</option>)}
                            </select>
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
                <p className="text-footnote text-ink2">고르면 바로 저장돼요.</p>
              </>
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
            {unsure > 0 && <>확인할 얼굴이 남은 사진 {unsure}장은 아이를 먼저 확인해 주세요.</>}
          </p>
        )}
        <label className="flex items-start gap-2 rounded-xl bg-fill px-3 py-2.5 text-footnote font-semibold text-ink">
          <input type="checkbox" checked={publishChecked} onChange={(e) => setPublishChecked(e.target.checked)} className="mt-0.5 size-5 shrink-0 accent-[var(--accent)]" />
          <span>사진 속 아이와 받는 가정을 확인했어요.</span>
        </label>
        <div className="grid grid-cols-[1fr_2fr] gap-2">
          <SubButton tone="tint" className="h-[52px]" onClick={closeConfirm}>닫기</SubButton>
          <PrimaryButton disabled={!publishChecked || publish.isPending} loading={publish.isPending} onClick={send}>{chosen.length}장 보내기</PrimaryButton>
        </div>
      </Sheet>

      <FaceSheet cid={cid} date={date} open={faces} onClose={() => setFaces(false)} />
    </div>
  );
}
