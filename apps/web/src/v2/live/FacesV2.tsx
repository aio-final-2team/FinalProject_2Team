import { AGENT } from "@/domain/agentNames";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { usePhotoUrl } from "@/api/feed";
import { Back, Check } from "./Icons";
import { OnState } from "./OnState";
import { AiLine, Face, thisWeek, useClassId, useKids } from "./media";
import { photoDate } from "@/features/notes/photos/photoDate";

/**
 * 얼굴 확인(v2). 구글 포토 "이 사람이 누구인가요?"처럼 한 장씩 넘긴다. 서버와 같게: 사진 AI가 자신 있는 얼굴은 이미 붙였고,
 * 여기에는 애매한 얼굴(ambiguous)만 온다. 후보 중에서 고르거나, 다른 아이·우리 반 아이 아님(child_id null)을 고른다.
 * 데이터: 반 사진 하루치(GET /classrooms/{id}/class-photos?taken_on) review 목록, 지정은 PATCH /class-photos/{photo}/faces/{face}.
 */
type Review = { id: string; photo_id: string; decision: string; box?: number[]; candidates: { child_id: string; percent: number }[] };

/** 확인할 사진 + 지금 묻는 얼굴 자리 표시(box = 원본 픽셀 x1,y1,x2,y2, PhotoViewer와 같은 규칙). 사진을 자르지 않아야 자리가 맞는다 */
function FacePhoto({ src, box }: { src?: string; box?: number[] }) {
  const [size, setSize] = useState<[number, number] | null>(null);
  if (!src) return <span className="pic" />;
  const [x1, y1, x2, y2] = box ?? [];
  const show = size && box?.length === 4;
  return (
    <div style={{ position: "relative", width: "fit-content", maxWidth: "100%", margin: "0 auto", overflow: "hidden", borderRadius: 14 }}>
      <img src={src} alt="확인할 사진" onLoad={(e) => setSize([e.currentTarget.naturalWidth, e.currentTarget.naturalHeight])} style={{ display: "block", maxWidth: "100%", maxHeight: 300, borderRadius: 14 }} />
      {show && <span aria-hidden style={{ position: "absolute", left: `${(x1 / size[0]) * 100}%`, top: `${(y1 / size[1]) * 100}%`, width: `${((x2 - x1) / size[0]) * 100}%`, height: `${((y2 - y1) / size[1]) * 100}%`, borderRadius: 8, border: "3px solid var(--blue)", boxShadow: "0 0 0 9999px rgba(11,31,58,.32)" }} />}
    </div>
  );
}
type Day = { items: { id: string; file_url: string; status?: string }[]; review: Review[] };

export default function FacesV2() {
  const cls = useClassId();
  const { today } = thisWeek();
  const [params] = useSearchParams();
  const date = photoDate(params.get("date"), today);
  const fromNotes = params.get("return") === "notes";
  const q = useQuery({ queryKey: ["v2-photo-day", cls, date], queryFn: () => api<Day>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${date}`), refetchInterval: (query) => query.state.data?.items.some((item) => item.status === "processing") ? 2000 : false });
  const kids = useKids();
  const [done, setDone] = useState<Record<string, string>>({});
  const [other, setOther] = useState(false);
  const [selected, setSelected] = useState<string | "not-class" | null>(null);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const list = (q.data?.review ?? []).filter((r) => r.decision === "ambiguous");
  const left = list.filter((r) => !done[r.id]);
  const processing = q.data?.items.some((item) => item.status === "processing") ?? false;
  const cur = left[0];
  const photo = cur && q.data?.items.find((p) => p.id === cur.photo_id);
  const img = usePhotoUrl(photo?.file_url ?? "");
  const kid = (id?: string) => kids.data?.find((k) => k.id === id);
  /* 알림장 활동 단계에서 왔으면 그 단계로 돌려보낸다(12/21) */
  const dateQuery = date === today ? "" : `&date=${date}`;
  const back = fromNotes ? { to: "/teacher/notes?step=activity", label: "알림장" } : { to: date === today ? "/teacher/photos" : `/teacher/photos?date=${date}`, label: "사진" };
  const assign = async (childId: string | null) => {
    if (!cur || saving) return;
    setSaving(true);
    setSaveError("");
    try {
      await api(`/api/v1/class-photos/${cur.photo_id}/faces/${cur.id}`, { method: "PATCH", body: JSON.stringify({ child_id: childId }) });
      setDone((v) => ({ ...v, [cur.id]: childId ?? "none" }));
      setOther(false);
      setSelected(null);
    } catch {
      setSaveError("확인 내용을 저장하지 못했어요. 다시 시도해 주세요.");
    } finally {
      setSaving(false);
    }
  };
  return (
    <>
      <header className="hd"><div className="f1"><Link to={back.to} className="back"><Back />{back.label}</Link><h1>사진 속 아이 확인</h1><p className="sub num">{fromNotes ? "" : "2 / 5 · "}{list.length ? `${list.length}개 중 ${list.length - left.length}개 확인` : processing ? "사진을 정리하고 있어요" : "사진 속 아이를 확인해요"}</p></div></header>
      <main className="main">
        {list.length > 0 && <div style={{ height: 6, borderRadius: 3, background: "var(--tint)", overflow: "hidden" }}><div style={{ width: `${((list.length - left.length) / list.length) * 100}%`, height: "100%", background: "var(--blue-fill)", transition: "width .3s" }} /></div>}
        {cur ? (
          <>
            <AiLine who={AGENT.photo}>표시한 얼굴이 누구인지 골라 주세요. 고른 뒤 확정하기를 눌러야 이름이 저장돼요.</AiLine>
            <section className="card" style={{ padding: 0, overflow: "hidden", gap: 0 }}>
              <div style={{ padding: "16px 16px 0" }}><FacePhoto key={cur.id} src={img.data} box={cur.box} /></div>
              <p style={{ padding: "12px 16px 0", fontSize: 16, fontWeight: 700 }}>이 얼굴은 누구인가요?</p>
              <div role="radiogroup" aria-label="후보 아이" style={{ display: "grid", gap: 8, padding: "10px 16px 16px" }}>
                {cur.candidates.map((c) => {
                  const on = selected === c.child_id;
                  return (
                    <button key={c.child_id} type="button" role="radio" aria-checked={on} disabled={saving} onClick={() => setSelected(c.child_id)}
                      style={{ display: "flex", alignItems: "center", gap: 12, width: "100%", textAlign: "left", padding: "10px 12px", borderRadius: 14, background: on ? "var(--tint)" : "var(--card)", boxShadow: on ? "inset 0 0 0 2px var(--blue)" : "inset 0 0 0 1px var(--line)" }}>
                      <Face name={kid(c.child_id)?.display_name ?? "?"} photo={kid(c.child_id)?.profile_photo} size={40} />
                      <div className="f1" style={{ minWidth: 0 }}><p className="t">{kid(c.child_id)?.display_name}</p><p className="m num">등록된 얼굴과 {c.percent}% 비슷해요</p></div>
                      <span aria-hidden style={{ flex: "none", width: 24, height: 24, borderRadius: "50%", display: "grid", placeItems: "center", color: "#fff", background: on ? "var(--blue-fill)" : "var(--card)", boxShadow: on ? "none" : "inset 0 0 0 2px var(--ink3)" }}>{on && <Check />}</span>
                    </button>
                  );
                })}
                {!cur.candidates.length && <p className="cap" style={{ padding: "4px 0" }}>자동으로 찾은 후보가 없어요. 반 아이 중에서 골라 주세요.</p>}
              </div>
            </section>
            {other ? (
              <section className="card">
                <div className="sh"><h2 style={{ fontSize: 15 }}>다른 아이</h2><button type="button" className="cap" onClick={() => setOther(false)}>후보로 돌아가기</button></div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(64px, 1fr))", gap: 10 }}>
                  {(kids.data ?? []).filter((k) => !cur.candidates.some((c) => c.child_id === k.id)).map((k) => (
                    <button key={k.id} type="button" disabled={saving} aria-pressed={selected === k.id} onClick={() => setSelected(k.id)} style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 4, borderRadius: 12, outline: selected === k.id ? "2px solid var(--blue)" : "none", outlineOffset: 4 }}>
                      <Face name={k.display_name} photo={k.profile_photo} size={44} />
                      <span style={{ fontSize: 12, fontWeight: selected === k.id ? 700 : 500 }}>{k.display_name}</span>
                    </button>
                  ))}
                </div>
              </section>
            ) : (
              <div className="row" style={{ gap: 8 }}>
                <button type="button" disabled={saving} className={`btn f1${selected === "not-class" ? " pri" : " gray"}`} aria-pressed={selected === "not-class"} onClick={() => setSelected("not-class")}>반 아이가 아니에요</button>
                <button type="button" disabled={saving} className="btn gray f1" onClick={() => setOther(true)}>다른 아이</button>
              </div>
            )}
            {saveError && <p className="why" role="alert" style={{ color: "#B42318", fontWeight: 700 }}>{saveError}</p>}
            <button type="button" className="b1" disabled={!selected || saving} onClick={() => selected && assign(selected === "not-class" ? null : selected)}>
              {saving ? "확정하는 중이에요" : selected === "not-class" ? "반 아이가 아닌 것으로 확정하기" : selected ? "이 아이로 확정하기" : "아이를 골라 주세요"}
            </button>
          </>
        ) : (
          !q.isLoading && (
            q.isError ? <OnState mood="error" title="얼굴 확인을 불러오지 못했어요">
                <button type="button" className="btn" onClick={() => void q.refetch()}>다시 불러오기</button>
              </OnState> : processing ? (
              <OnState mood="working" status title="사진을 정리하고 있어요" sub="얼굴 확인이 준비되면 여기에 보여드릴게요." />
            ) : q.data?.items.length ? (
              <OnState mood={list.length ? "done" : "empty"} title={list.length ? "얼굴 확인을 마쳤어요" : "확인할 얼굴이 없어요"}>
                {fromNotes ? <Link to={back.to} className="btn" style={{ alignSelf: "stretch" }}>{back.label}으로 돌아가기</Link> : <Link to={`/teacher/photos?step=destination${dateQuery}`} className="b1" style={{ alignSelf: "stretch" }}>다음 · 보낼 곳 고르기</Link>}
              </OnState>
            ) : (
              <OnState title="사진이 아직 없어요">
                <Link to={back.to} className="btn" style={{ alignSelf: "stretch" }}>{back.label}으로 돌아가기</Link>
              </OnState>
            )
          )
        )}
      </main>
    </>
  );
}
