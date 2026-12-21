import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { usePhotoUrl } from "@/api/feed";
import { Back, Check } from "./Icons";
import { AiLine, Face, thisWeek, useClassId, useKids } from "./media";

/**
 * 얼굴 확인(v2). 구글 포토 "이 사람이 누구인가요?"처럼 한 장씩 넘긴다. 서버와 같게: 사진 AI가 자신 있는 얼굴은 이미 붙였고,
 * 여기에는 애매한 얼굴(ambiguous)만 온다. 후보 중에서 고르거나, 다른 아이·우리 반 아이 아님(child_id null)을 고른다.
 * 데이터: 반 사진 하루치(GET /classrooms/{id}/class-photos?taken_on) review 목록, 지정은 PATCH /class-photos/{photo}/faces/{face}.
 */
type Review = { id: string; photo_id: string; decision: string; candidates: { child_id: string; percent: number }[] };
type Day = { items: { id: string; file_url: string }[]; review: Review[] };

export default function FacesV2() {
  const cls = useClassId();
  const { today } = thisWeek();
  const fromNotes = useSearchParams()[0].get("return") === "notes";
  const q = useQuery({ queryKey: ["v2-photo-day", cls, today], queryFn: () => api<Day>(`/api/v1/classrooms/${cls}/class-photos?taken_on=${today}`) });
  const kids = useKids();
  const [done, setDone] = useState<Record<string, string>>({});
  const [other, setOther] = useState(false);
  const list = (q.data?.review ?? []).filter((r) => r.decision === "ambiguous");
  const left = list.filter((r) => !done[r.id]);
  const cur = left[0];
  const photo = cur && q.data?.items.find((p) => p.id === cur.photo_id);
  const img = usePhotoUrl(photo?.file_url ?? "");
  const kid = (id?: string) => kids.data?.find((k) => k.id === id);
  /* 알림장 활동 단계에서 왔으면 그 단계로 돌려보낸다(12/21) */
  const back = fromNotes ? { to: "/teacher/notes?step=activity", label: "알림장" } : { to: "/teacher/photos", label: "사진" };
  const top = cur?.candidates[0];
  const assign = async (childId: string | null) => {
    await api(`/api/v1/class-photos/${cur.photo_id}/faces/${cur.id}`, { method: "PATCH", body: JSON.stringify({ child_id: childId }) });
    setDone((v) => ({ ...v, [cur.id]: childId ?? "none" }));
    setOther(false);
  };
  return (
    <>
      <header className="hd"><div className="f1"><Link to={back.to} className="back"><Back />{back.label}</Link><h1>얼굴 확인</h1><p className="sub num">{list.length ? `${list.length}장 중 ${list.length - left.length}장 확인` : "오늘 사진"}</p></div></header>
      <main className="main">
        {list.length > 0 && <div style={{ height: 6, borderRadius: 3, background: "var(--fill2)", overflow: "hidden" }}><div style={{ width: `${((list.length - left.length) / list.length) * 100}%`, height: "100%", background: "var(--blue)", transition: "width .3s" }} /></div>}
        {cur && top ? (
          <>
            <AiLine who="사진 AI">누구인지 확실하지 않아서 붙이지 않았어요. 후보 {cur.candidates.length}명 중에서 골라 주세요.</AiLine>
            <section className="card" style={{ padding: 0, overflow: "hidden", gap: 0 }}>
              <div style={{ padding: "16px 16px 0" }}>{img.data ? <img src={img.data} alt="확인할 사진" className="pic lg mid" /> : <span className="pic" />}</div>
              <div className="list" style={{ padding: "4px 16px" }}>
                {cur.candidates.map((c) => (
                  <button key={c.child_id} type="button" className="li" style={{ width: "100%", textAlign: "left" }} onClick={() => assign(c.child_id)}>
                    <Face name={kid(c.child_id)?.display_name ?? "?"} photo={kid(c.child_id)?.profile_photo} size={40} />
                    <div className="f1"><p className="t">{kid(c.child_id)?.display_name}</p><p className="m num">등록된 얼굴과 {c.percent}% 비슷해요</p></div>
                    <span className="btn sm" style={{ height: 34 }}>이 아이</span>
                  </button>
                ))}
              </div>
            </section>
            {other ? (
              <section className="card">
                <div className="sh"><h2 style={{ fontSize: 15 }}>누구인가요?</h2><button type="button" className="cap" onClick={() => setOther(false)}>닫기</button></div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(64px, 1fr))", gap: 10 }}>
                  {(kids.data ?? []).filter((k) => !cur.candidates.some((c) => c.child_id === k.id)).map((k) => (
                    <button key={k.id} type="button" onClick={() => assign(k.id)} style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 4 }}>
                      <Face name={k.display_name} photo={k.profile_photo} size={44} />
                      <span style={{ fontSize: 12 }}>{k.display_name}</span>
                    </button>
                  ))}
                </div>
              </section>
            ) : (
              <div className="row" style={{ gap: 8 }}>
                <button type="button" className="btn gray f1" onClick={() => assign(null)}>우리 반 아이 아니에요</button>
                <button type="button" className="btn gray f1" onClick={() => setOther(true)}>다른 아이</button>
              </div>
            )}
          </>
        ) : (
          !q.isLoading && (
            <section className="card" style={{ alignItems: "center", textAlign: "center", padding: 28 }}>
              <span className="ibx ok" style={{ width: 48, height: 48 }}><Check /></span>
              <p className="hl">{list.length ? "얼굴 확인을 마쳤어요" : "확인할 얼굴이 없어요"}</p>
              {list.length > 0 && <Link to={back.to} className="btn" style={{ alignSelf: "stretch" }}>{back.label}으로 돌아가기</Link>}
            </section>
          )
        )}
      </main>
    </>
  );
}
