import { LoadFail, OnState } from "./OnState";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { Face, useClassId, useKids } from "./media";
import { Head } from "./MoreParts";

/* ── 보호자 동의 현황 (API: 반 동의 현황). 하이클래스 응답 현황처럼 맨 위 막대 하나 + 미동의 먼저 ── */
type ChildConsent = { child_id: string; display_name: string; guardians_total: number; guardians_complete: number; complete: boolean };
export function ConsentsV2() {
  const cls = useClassId();
  const q = useQuery({ queryKey: ["class-consents", cls], queryFn: () => api<{ items: ChildConsent[] }>(`/api/v1/classrooms/${cls}/consents`).then((r) => r.items) });
  const kids = useKids();
  const [only, setOnly] = useState(false);
  const rows = [...(q.data ?? [])].sort((a, b) => Number(a.complete) - Number(b.complete));
  const done = rows.filter((r) => r.complete).length;
  const shown = only ? rows.filter((r) => !r.complete) : rows;
  const photo = (id: string) => kids.data?.find((k) => k.id === id)?.profile_photo;
  return (
    <>
      <Head title="보호자 동의 현황" sub="우리 반" />
      <main className="main">
        {rows.length > 0 && (
          <section className="card">
            <div className="row" style={{ alignItems: "baseline", gap: 6 }}><b className="num" style={{ fontSize: 26, letterSpacing: "-.02em" }}>{done}</b><span className="cap" style={{ fontSize: 14 }}>/ {rows.length}명 동의 완료</span></div>
            <div style={{ height: 8, borderRadius: 4, background: "var(--tint)", overflow: "hidden" }}><div style={{ width: `${(done / rows.length) * 100}%`, height: "100%", background: "var(--ok)", borderRadius: 4 }} /></div>
            <p className="cap">{rows.length - done > 0 ? `${rows.length - done}명은 보호자 동의가 아직 다 오지 않았어요.` : "모든 아이가 보호자 동의를 받았어요. 보호자가 두 분이면 한 분만 동의해도 돼요."}</p>
          </section>
        )}
        {q.isSuccess && !rows.length && <OnState title="반에 등록된 아이가 없어요" />}
        {rows.length > 0 && <>
        <div className="chips"><button type="button" className={`pill${only ? "" : " on"}`} onClick={() => setOnly(false)}>전체 {rows.length}</button><button type="button" className={`pill${only ? " on" : ""}`} onClick={() => setOnly(true)}>미동의 {rows.length - done}</button></div>
        <section className="card flush"><div className="list">
          {shown.map((r) => (
            <div key={r.child_id} className="li">
              <Face name={r.display_name} photo={photo(r.child_id)} />
              <div className="f1"><p className="t">{r.display_name}</p><p className="m num">보호자 {r.guardians_total}명 중 {r.guardians_complete}명 동의</p></div>
              <span className={`chip${r.complete ? " ok" : ""}`}>{r.complete ? "동의 완료" : "동의 전"}</span>
            </div>
          ))}
        </div></section>
        </>}
        {q.isError && <LoadFail title="동의 현황을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
      </main>
    </>
  );
}
