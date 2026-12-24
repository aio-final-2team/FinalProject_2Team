/* 얼굴 등록 현황 (12/22). 보호자 동의 현황과 같은 짜임: 맨 위 막대 하나 + 등록 전 먼저.
   API: GET /classrooms/{id}/face-enrollments (태웅님 12/22 답, #570에 같이 들어감). 그 반 담임만, 얼굴 사진은 안 나오고 상태만.
   none = 등록 전이거나 보호자가 얼굴 찾기에 동의하지 않음. 등록은 보호자 앱에서만 한다. */
import { useState } from "react";
import { Link } from "react-router";
import { ApiError } from "@/api/client";
import { useFaceEnrollments, type FaceEnrollment } from "@/api/consult";
import { Back } from "./Icons";
import { Face, useClassId, useKids } from "./media";
import { OnLine, OnState } from "./OnState";

const ORDER: Record<FaceEnrollment["status"], number> = { failed: 0, none: 1, processing: 2, ready: 3 };
const CHIP: Record<FaceEnrollment["status"], { t: string; c: string }> = {
  ready: { t: "등록 완료", c: "chip ok" },
  processing: { t: "등록 중", c: "chip ai" },
  failed: { t: "다시 등록 필요", c: "chip" },
  none: { t: "등록 전", c: "chip" },
};
const md = (iso: string) => { const k = new Date(new Date(iso).getTime() + 9 * 3_600_000); return `${k.getUTCMonth() + 1}월 ${k.getUTCDate()}일`; };
const line = (r: FaceEnrollment) =>
  r.status === "ready" ? (r.updated_at ? `${md(r.updated_at)}에 등록했어요` : "등록했어요")
  : r.status === "processing" ? "보호자가 올린 사진을 정리하고 있어요"
  : r.status === "failed" ? "보호자가 처음부터 다시 찍어야 해요"
  : "보호자가 아직 등록하지 않았어요";

export function FaceStatusV2() {
  const cls = useClassId();
  const q = useFaceEnrollments(cls);
  const kids = useKids();
  const [only, setOnly] = useState(false);
  const rows = [...(q.data ?? [])].sort((a, b) => ORDER[a.status] - ORDER[b.status] || a.display_name.localeCompare(b.display_name, "ko"));
  const done = rows.filter((r) => r.status === "ready").length;
  const shown = only ? rows.filter((r) => r.status !== "ready") : rows;
  const photo = (id: string) => kids.data?.find((k) => k.id === id)?.profile_photo;
  const err = q.error instanceof ApiError ? q.error : null;
  return (
    <>
      <header className="hd"><div className="f1"><Link to="/teacher/all" className="back"><Back />전체</Link><h1>얼굴 등록 현황</h1><p className="sub num">우리 반</p></div></header>
      <main className="main">
        {q.isLoading && <div className="card" style={{ height: 120 }} />}
        {err?.status === 403 && <OnState mood="error" title="담임 반만 볼 수 있어요" sub="다른 반의 얼굴 등록 현황은 그 반 담임 선생님이 볼 수 있어요." />}
        {q.isError && err?.status !== 403 && <OnState mood="error" title="얼굴 등록 현황을 불러오지 못했어요" sub="잠시 뒤 다시 열어 주세요."><button type="button" className="btn" onClick={() => q.refetch()}>다시 불러오기</button></OnState>}
        {q.isSuccess && rows.length === 0 && <OnState title="반에 등록된 아이가 없어요" />}
        {rows.length > 0 && (
          <>
            {rows.some((r) => r.status === "processing") && <OnLine motion="scan">보호자가 찍은 얼굴 {rows.filter((r) => r.status === "processing").length}건을 등록하고 있어요</OnLine>}
            <section className="card">
              <div className="row" style={{ alignItems: "baseline", gap: 6 }}><b className="num" style={{ fontSize: 26, letterSpacing: "-.02em" }}>{done}</b><span className="cap" style={{ fontSize: 14 }}>/ {rows.length}명 등록 완료</span></div>
              <div style={{ height: 8, borderRadius: 4, background: "var(--tint)", overflow: "hidden" }}><div className="cs-grow" style={{ width: `${(done / rows.length) * 100}%`, height: "100%", background: "var(--ok)", borderRadius: 4 }} /></div>
              <p className="cap">{done < rows.length ? `${rows.length - done}명은 아직 얼굴 등록 전이에요.` : "모든 아이의 얼굴이 등록됐어요"}</p>
            </section>
            <div className="chips">
              <button type="button" className={`pill${only ? "" : " on"}`} onClick={() => setOnly(false)}>전체 {rows.length}</button>
              <button type="button" className={`pill${only ? " on" : ""}`} onClick={() => setOnly(true)}>등록 전 {rows.length - done}</button>
            </div>
            {shown.length === 0
              ? <OnState mood="done" title="등록 전인 아이가 없어요" />
              : <section className="card flush"><div className="list">
                  {shown.map((r) => (
                    <div key={r.child_id} className="li cs-in">
                      <Face name={r.display_name} photo={photo(r.child_id)} />
                      <div className="f1"><p className="t">{r.display_name}</p><p className="m num">{line(r)}</p></div>
                      <span className={CHIP[r.status].c}>{CHIP[r.status].t}</span>
                    </div>
                  ))}
                </div></section>}
            <p className="fn" style={{ padding: "0 4px" }}>얼굴 등록은 보호자가 앱에서 해요. 보호자가 얼굴 찾기에 동의하지 않았으면 등록 전으로 보여요. 등록 전이어도 얼굴 찾기에 동의한 아이는 원에 있는 아이 사진과 선생님이 확인한 얼굴로 반 사진에서 찾아요. 이 화면에는 얼굴 사진이 나오지 않아요.</p>
          </>
        )}
      </main>
    </>
  );
}
