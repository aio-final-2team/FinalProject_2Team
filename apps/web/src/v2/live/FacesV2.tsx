import { AGENT } from "@/domain/agentNames";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { useClassroomConsents } from "@/api/consents";
import { blockedFaces, settleBlocked } from "./blockedFaces";
import { usePhotoUrl } from "@/api/feed";
import { Back, Check } from "./Icons";
import { OnState, LoadFail, Fail } from "./OnState";
import { AiLine, Face, KidGrid, thisWeek, useClassId, useKids } from "./media";
import { photoDate } from "@/features/notes/photos/photoDate";
import PhotoViewer, { type ViewFace } from "./PhotoViewer";

/**
 * 얼굴 확인(v2). 구글 포토 "이 사람이 누구인가요?"처럼 한 장씩 넘긴다. 서버와 같게: 사진 AI가 자신 있는 얼굴은 이미 붙였고,
 * 여기에는 애매한 얼굴(ambiguous)만 온다. 후보 중에서 고르거나, 다른 아이·우리 반 아이 아님(child_id null)을 고른다.
 * 데이터: 반 사진 하루치(GET /classrooms/{id}/class-photos?taken_on) review 목록, 지정은 PATCH /class-photos/{photo}/faces/{face}.
 */
type Review = { id: string; photo_id: string; decision: string; current_child_id?: string | null; box?: number[]; candidates: { child_id: string; percent?: number }[] };

/** 확인할 얼굴을 크게(box = 원본 픽셀 x1,y1,x2,y2, PhotoViewer와 같은 규칙). 얼굴 둘레를 정사각으로 잘라 키우고, 누르면 사진 전체(PhotoViewer).
    12/24 QA: 반 전체 사진에서 얼굴 표시가 손톱만 해서 누구인지 볼 수 없었다 */
function FacePhoto({ src, box, onOpen }: { src?: string; box?: number[]; onOpen: () => void }) {
  const [size, setSize] = useState<[number, number] | null>(null);
  if (!src) return <span className="pic" />;
  if (!size || box?.length !== 4) return <img src={src} alt="확인할 사진" onLoad={(e) => setSize([e.currentTarget.naturalWidth, e.currentTarget.naturalHeight])} style={{ display: "block", maxWidth: "100%", maxHeight: 300, margin: "0 auto", borderRadius: 14 }} />;
  const [w, h] = size;
  const [x1, y1, x2, y2] = box;
  const side = Math.min(Math.max(x2 - x1, y2 - y1) * 2.2, w, h);
  const cx = Math.min(Math.max((x1 + x2 - side) / 2, 0), w - side);
  const cy = Math.min(Math.max((y1 + y2 - side) / 2, 0), h - side);
  const pct = (v: number) => `${(v / side) * 100}%`;
  return (
    <button type="button" onClick={onOpen} style={{ display: "block", width: "min(100%, 280px)", margin: "0 auto" }}>
      <span style={{ position: "relative", display: "block", aspectRatio: "1", overflow: "hidden", borderRadius: 14 }}>
        <img src={src} alt="확인할 얼굴" style={{ position: "absolute", maxWidth: "none", height: "auto", width: pct(w), left: pct(-cx), top: pct(-cy) }} />
        <span aria-hidden style={{ position: "absolute", left: pct(x1 - cx), top: pct(y1 - cy), width: pct(x2 - x1), height: pct(y2 - y1), borderRadius: 8, border: "3px solid var(--blue)" }} />
      </span>
      <span className="cap" style={{ display: "block", marginTop: 6, textAlign: "center" }}>눌러서 사진 전체 보기</span>
    </button>
  );
}
type Day = { items: { id: string; file_url: string; status?: string; faces?: (ViewFace & { candidates?: Review["candidates"] })[] }[]; review: Review[] };

export default function FacesV2() {
  const cls = useClassId();
  const { today } = thisWeek();
  const [params] = useSearchParams();
  const date = photoDate(params.get("date"), today);
  const returnParam = params.get("return") ?? "";
  const fromNotes = returnParam === "notes";
  const fromChild = returnParam.startsWith("child:") ? returnParam.slice(6) : "";
  const focusPhoto = params.get("photo") ?? "";
  const focusFace = params.get("face") ?? "";
  const q = useQuery({ queryKey: ["v2-photo-day", cls, date], queryFn: () => api<Day>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${date}`), refetchInterval: (query) => query.state.data?.items.some((item) => item.status === "processing") ? 2000 : false });
  const kids = useKids();
  const qc = useQueryClient();
  const [done, setDone] = useState<Record<string, string>>({});
  const [wasQueue, setWasQueue] = useState(false);
  const [other, setOther] = useState(false);
  const [selected, setSelected] = useState<string | "not-class" | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [full, setFull] = useState(false);
  /* 흐려서 뺀 사진의 얼굴은 묻지 않는다. 선생님이 그 사진을 다시 넣었거나 사진에서 직접 눌러 온 때만 */
  const withBlurry = params.get("blurry") === "1";
  const toReview = (p: Day["items"][number], f: NonNullable<Day["items"][number]["faces"]>[number]): Review => {
    const rest = f.candidates ?? [];
    const current = f.child_id ? rest.find((c) => c.child_id === f.child_id) ?? { child_id: f.child_id } : null;
    return {
      id: f.id,
      photo_id: p.id,
      decision: f.decision,
      current_child_id: f.child_id,
      box: f.box,
      candidates: current ? [current, ...rest.filter((c) => c.child_id !== current.child_id)] : rest,
    };
  };
  const ambiguous = (q.data?.review ?? []).filter((r) => r.decision === "ambiguous" && (withBlurry || q.data?.items.find((p) => p.id === r.photo_id)?.status !== "blurry"));
  /* 보내기에서 서버가 막은 얼굴도 여기서 정한다. 이미 붙은 이름은 맨 위 후보로 두고, 맞으면 그대로 확정하면 된다 */
  const blocked = useMemo(() => blockedFaces(cls, date), [cls, date]);
  const queue: Review[] = [...ambiguous, ...blocked.filter((b) => !ambiguous.some((r) => r.id === b.face_id)).flatMap((b) => {
    const p = q.data?.items.find((x) => x.id === b.photo_id && ["ready", "blurry"].includes(x.status ?? "")), f = p?.faces?.find((x) => x.id === b.face_id);
    return p && f ? [toReview(p, f)] : [];
  })];
  /* 사진 보기에서 이미 정해진 얼굴을 눌러 왔을 때: 그 얼굴 하나만 열어 다른 아이나 반 아이 아님으로 바꿀 수 있다 */
  const focusedPhoto = focusPhoto ? q.data?.items.find((x) => x.id === focusPhoto && !["processing", "failed", "removed"].includes(x.status ?? "")) : undefined;
  const focusedFace = focusedPhoto && focusFace ? focusedPhoto.faces?.find((x) => x.id === focusFace) : undefined;
  const focusedInQueue = focusedFace ? queue.find((r) => r.id === focusedFace.id) : undefined;
  const editOne = Boolean(focusPhoto && focusFace && !focusedInQueue && !wasQueue);
  const list: Review[] = editOne
    ? (focusedPhoto && focusedFace ? [toReview(focusedPhoto, focusedFace)] : [])
    : focusedInQueue
      ? [focusedInQueue, ...queue.filter((r) => r.id !== focusedInQueue.id)]
      : queue;
  /* 서버는 얼굴 찾기에 동의한 우리 반 아이만 받는다(check_child). 사진 화면의 아이 고르기와 같게 흐리게 둔다 */
  const consents = useClassroomConsents(list.length ? cls : undefined);
  const noConsent = (id: string) => !!consents.data && !consents.data.some((c) => c.child_id === id && c.complete);
  const left = list.filter((r) => !done[r.id]);
  const processing = q.data?.items.some((item) => item.status === "processing") ?? false;
  const cur = left[0];
  const photo = cur && q.data?.items.find((p) => p.id === cur.photo_id);
  const img = usePhotoUrl(photo?.file_url ?? "");
  const kid = (id?: string) => kids.data?.find((k) => k.id === id);
  /* 알림장 활동 단계·아이 상세에서 왔으면 그 화면으로 돌려보낸다 */
  const dateQuery = date === today ? "" : `&date=${date}`;
  const back = fromNotes
    ? { to: "/teacher/notes?step=activity", label: "알림장", backText: "알림장으로 돌아가기" }
    : fromChild
      ? { to: `/teacher/child?id=${encodeURIComponent(fromChild)}`, label: "아이", backText: "아이 화면으로 돌아가기" }
      : { to: date === today ? "/teacher/photos" : `/teacher/photos?date=${date}`, label: "사진", backText: "사진으로 돌아가기" };
  const photoPublished = (photo ?? focusedPhoto)?.status === "published";
  const hasUnsettledOther = (photo?.faces ?? []).some((f) => f.id !== cur?.id && !f.child_id && !f.decided_by && !f.decided_at);
  const assign = async (childId: string | null) => {
    if (!cur || saving) return;
    setSaving(true);
    setSaveError("");
    try {
      await api(`/api/v1/class-photos/${cur.photo_id}/faces/${cur.id}`, { method: "PATCH", body: JSON.stringify({ child_id: childId }) });
      if (!editOne) setWasQueue(true);
      settleBlocked(cls, date, cur.id);
      void qc.invalidateQueries({ queryKey: ["class-photos", cls, date] }); /* 사진·아이 화면으로 돌아가면 바로 맞게 */
      void qc.invalidateQueries({ queryKey: ["v2-photo-day", cls, date] });
      void qc.invalidateQueries({ queryKey: ["v2-day-photos", cls, date] });
      setDone((v) => ({ ...v, [cur.id]: childId ?? "none" }));
      setOther(false);
      setSelected(null);
    } catch (e) {
      /* 이미 붙은 아이, 지워진 얼굴 자료처럼 서버가 까닭을 주면 그대로 보인다 */
      setSaveError(e instanceof ApiError && e.status < 500 ? (e.details as { problem?: string } | undefined)?.problem ?? e.message : "확인 내용을 저장하지 못했어요. 다시 눌러 주세요.");
    } finally {
      setSaving(false);
    }
  };
  return (
    <>
      <header className="hd"><div className="f1"><Link to={back.to} className="back"><Back />{back.label}</Link><h1>{editOne ? "사진 속 아이 바꾸기" : "사진 속 아이 확인"}</h1><p className="sub num">{editOne ? (photoPublished ? "이미 가정에 보낸 사진이에요" : "다른 아이로 바꾸거나 반 아이가 아님으로 정할 수 있어요") : list.length ? `${list.length}개 중 ${list.length - left.length}개 확인` : processing ? "사진을 정리하고 있어요" : "사진 속 아이를 확인해요"}</p></div></header>
      <main className="main">
        {!editOne && list.length > 0 && <div style={{ height: 6, borderRadius: 3, background: "var(--tint)", overflow: "hidden" }}><div style={{ width: `${((list.length - left.length) / list.length) * 100}%`, height: "100%", background: "var(--blue-fill)", transition: "width var(--dur-fast) var(--ease-out)" }} /></div>}
        {cur ? (
          <>
            <AiLine who={AGENT.photo}>
              {editOne
                ? (photoPublished
                    ? (hasUnsettledOther
                        ? "이미 가정에 보낸 사진이에요. 이름을 바꾸면 사진 정보에 바로 반영돼요."
                        : "이미 가정에 보낸 사진이에요. 이름을 바꾸면 앞서 보던 집에서는 보이지 않고, 바뀐 아이 집에서만 볼 수 있어요.")
                    : "표시한 얼굴이 다른 아이라면 아래에서 바꾸거나 '반 아이가 아니에요'를 골라 주세요. 확정하기를 눌러야 이름이 저장돼요.")
                : "표시한 얼굴이 누구인지 골라 주세요. %는 반 아이 중 누구일지 나눈 짐작이라 낮으면 확실하지 않아요. 고른 뒤 확정하기를 눌러야 이름이 저장돼요."}
            </AiLine>
            <section className="card" style={{ padding: 0, overflow: "hidden", gap: 0 }}>
              <div style={{ padding: "16px 16px 0" }}><FacePhoto key={cur.id} src={img.data} box={cur.box} onOpen={() => setFull(true)} /></div>
              <p style={{ padding: "12px 16px 0", fontSize: 16, fontWeight: 700 }}>이 얼굴은 누구인가요?</p>
              <div role="radiogroup" aria-label="후보 아이" style={{ display: "grid", gap: 8, padding: "10px 16px 16px" }}>
                {cur.candidates.map((c) => {
                  const on = selected === c.child_id;
                  const isCurrent = !!cur.current_child_id && c.child_id === cur.current_child_id;
                  const subLabel = isCurrent
                    ? (c.percent === undefined ? "지금 붙은 이름" : `지금 붙은 이름 · ${AGENT.photo} 짐작 ${c.percent}%`)
                    : c.percent === undefined ? "지금 붙은 이름" : `${AGENT.photo} 짐작 ${c.percent}%`;
                  return (
                    <button key={c.child_id} type="button" role="radio" aria-checked={on} disabled={saving || noConsent(c.child_id)} onClick={() => setSelected(c.child_id)}
                      style={{ display: "flex", alignItems: "center", gap: 12, width: "100%", textAlign: "left", padding: "10px 12px", borderRadius: 14, opacity: noConsent(c.child_id) ? 0.45 : 1, background: on ? "var(--tint)" : "var(--card)", boxShadow: on ? "inset 0 0 0 2px var(--blue)" : "inset 0 0 0 1px var(--line)" }}>
                      <Face name={kid(c.child_id)?.display_name ?? "?"} photo={kid(c.child_id)?.profile_photo} size={40} />
                      <div className="f1" style={{ minWidth: 0 }}><p className="t">{kid(c.child_id)?.display_name}</p><p className="m num">{subLabel}</p></div>
                      <span aria-hidden style={{ flex: "none", width: 24, height: 24, borderRadius: "50%", display: "grid", placeItems: "center", color: "#fff", background: on ? "var(--blue-fill)" : "var(--card)", boxShadow: on ? "none" : "inset 0 0 0 2px var(--ink3)" }}>{on && <Check />}</span>
                    </button>
                  );
                })}
                {(other ? kids.data ?? [] : cur.candidates.map((c) => ({ id: c.child_id }))).some((k) => noConsent(k.id)) && <p className="cap">흐린 아이는 보호자가 아직 얼굴 찾기에 동의하지 않아 고를 수 없어요.</p>}
                {!cur.candidates.length && <p className="cap" style={{ padding: "4px 0" }}>{editOne && focusedFace?.decided_by ? "지금은 반 아이가 아닌 것으로 되어 있어요. 반 아이 중에서 골라 바꿀 수 있어요." : "자동으로 찾은 후보가 없어요. 반 아이 중에서 골라 주세요."}</p>}
              </div>
            </section>
            {other ? (
              <section className="card">
                <div className="sh"><h2 style={{ fontSize: 15 }}>다른 아이</h2><button type="button" className="cap" onClick={() => setOther(false)}>후보로 돌아가기</button></div>
                <KidGrid kids={(kids.data ?? []).filter((k) => !cur.candidates.some((c) => c.child_id === k.id))} on={(id) => selected === id} off={noConsent} onPick={setSelected} disabled={saving} />
              </section>
            ) : (
              <div className="row" style={{ gap: 8 }}>
                <button type="button" disabled={saving} className={`btn f1${selected === "not-class" ? " pri" : " gray"}`} aria-pressed={selected === "not-class"} onClick={() => setSelected("not-class")}>반 아이가 아니에요</button>
                <button type="button" disabled={saving} className="btn gray f1" onClick={() => setOther(true)}>다른 아이</button>
              </div>
            )}
            <button type="button" className="b1" disabled={!selected || saving} onClick={() => selected && assign(selected === "not-class" ? null : selected)}>
              {saving ? "확정하는 중이에요" : selected === "not-class" ? "반 아이가 아닌 것으로 확정하기" : selected ? "이 아이로 확정하기" : "아이를 골라 주세요"}
            </button>
            {saveError && <Fail>{saveError}</Fail>}
          </>
        ) : (
          !q.isLoading && (
            q.isError ? <LoadFail title="얼굴 확인을 불러오지 못했어요" onRetry={() => void q.refetch()} /> : processing ? (
              <OnState mood="working" status title="사진을 정리하고 있어요" sub="얼굴 확인이 준비되면 여기에 보여드릴게요." />
            ) : q.data?.items.length ? (
              <OnState
                mood={list.length ? "done" : "empty"}
                title={editOne ? (list.length ? "사진 속 아이를 바꿨어요" : "바꿀 얼굴을 찾지 못했어요") : list.length ? "얼굴 확인을 마쳤어요" : "확인할 얼굴이 없어요"}
                sub={editOne && list.length && photoPublished ? "이미 보낸 사진이라 바뀐 아이 가정에 맞게 바로 반영돼요." : undefined}
              >
                {editOne || fromNotes || fromChild ? <Link to={back.to} className="b1" style={{ alignSelf: "stretch" }}>{back.backText}</Link> : <Link to={`/teacher/photos?step=destination${dateQuery}`} className="b1" style={{ alignSelf: "stretch" }}>다음 · 가정에 보낼 사진 고르기</Link>}
              </OnState>
            ) : (
              <OnState title="사진이 아직 없어요">
                <Link to={back.to} className="btn" style={{ alignSelf: "stretch" }}>{back.backText}</Link>
              </OnState>
            )
          )
        )}
      </main>
      {full && photo && <PhotoViewer photos={[photo]} start={0} onClose={() => setFull(false)} name={(id) => kid(id)?.display_name ?? ""} date={date === today ? undefined : date} editFaces={false} />}
    </>
  );
}
