/* 학부모 v2 · 알림장 상세. 캔버스 P4 형태 그대로: 대표 사진 → 항목별 칸 → '선생님이 확인하고 보낸 알림장' + 답장.
   답장은 유치온 친구로 이어진다(같은 아이·날짜를 넘김, 공용 인계 12/22). */
import { useState } from "react";
import { Link, useParams } from "react-router";
import { useMeals } from "@/api/meals";
import { useSuppliesCheck } from "@/api/notes";
import { kstDate, kstDay } from "@/api/staff";
import { PARENT_LABEL, type Status } from "@/domain/status";
import { AuthPhoto } from "@/components/AuthPhoto";
import PhotoZoom from "./PhotoZoom";
import { itemLabel, nameI, noMd, type DailyNote, type NoteItem } from "@/domain/notes";
import { BackTop, useBackTo } from "./ParentV2Layout";
import { hm, md, useChild, useMealPhoto, useNotesOn } from "./data";
import { mealLegend } from "./allergy";
import { BState } from "./BState";
import { KidPick } from "./KidPick";

const ORDER = ["day", "child", "medication", "pickup", "inquiry", "meal", "supplies"];
/* 목록에 없는 줄 종류는 맨 위가 아니라 맨 아래로(indexOf가 -1이면 맨 위로 올라간다) */
const order = (key: string) => (ORDER.includes(key) ? ORDER.indexOf(key) : ORDER.length);

export default function NoteV2() {
  const { date = "" } = useParams();
  const { child } = useChild();
  const back = useBackTo({ to: "/parent/home", label: "홈" });
  const notes = useNotesOn(date, !!date);
  const note = notes.data?.find((n) => n.child_id === child?.id);
  const check = useSuppliesCheck(note?.id);
  const items = [...(note?.content.items ?? [])].filter((i) => i.value?.trim()).sort((a, b) => order(a.key) - order(b.key));
  const label = (key: string, l: string) => (key === "day" ? "오늘 반 활동" : key === "child" ? `${child ? nameI(child.display_name) : "아이"} 이야기` : key === "meal" ? "오늘 식단" : key === "medication" || key === "pickup" ? "보호자 요청" : l);
  const checked = note?.supplies_checked_at || check.data?.supplies_checked_at;
  /* 12/23 성주: 지난 알림장은 받은 그대로 보는 기록. 답장·챙겼어요 버튼은 오늘 알림장에만 두고, 지난 것엔 내가 보낸 답장만 함께 보인다 */
  const past = !!date && date < kstDate(0);
  const replies = note?.replies ?? [];

  return (
    <>
      <BackTop {...back} title={`${date ? md(date) : ""} 알림장`} sub={note ? `${child?.display_name ?? ""} · 선생님 · ${hm(note.sent_at)}` : undefined} />
      <main className="body">
        <KidPick disabled={check.isPending} onPick={() => check.reset()} />
        {notes.isPending ? <div className="skel" style={{ height: 240 }} /> : notes.isError ? (
          <BState face="sorry"><h3>알림장을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => notes.refetch()}>다시 불러오기</button></BState>
        ) : !note ? (
          <BState face="guide"><h3>이 날 받은 알림장이 없어요</h3><p className="muted">선생님이 보내면 홈에 먼저 보여요.</p></BState>
        ) : (
          <>
            {/* #681 9번: 알림장 사진을 모두 보이고, 누르면 크게 본다(넘겨 보기·Esc 닫기) */}
            {!!note.photos?.length && <NotePhotos key={note.id} photos={note.photos} />}
            <article className="card" style={{ gap: 12 }}>
              {items.map((i, k) => (
                <div key={k} className="nsec">
                  <b>{label(i.key, itemLabel(i))}</b>
                  {i.key === "medication" || i.key === "pickup" ? (
                    <div className="between"><p style={{ fontSize: 14.5, margin: 0 }}>{noMd(i.value)}</p><span className="pill ok">{i.key === "pickup" ? "하원" : itemLabel(i)}</span></div>
                  ) : i.key === "supplies" ? (
                    <div className="between" style={{ alignItems: "flex-start" }}>
                      <p style={{ fontSize: 14.5, margin: 0 }}>{noMd(i.value)}</p>
                      {checked ? <span className="pill ok">챙겼어요 · {hm(checked)}</span> : past ? null : <button type="button" className="btn ghost" style={{ height: 34, fontSize: 13 }} disabled={check.isPending} onClick={() => check.mutate()}>{check.isPending ? "알리는 중" : "챙겼어요"}</button>}
                    </div>
                  ) : (
                    <p style={{ fontSize: 14.5, margin: 0 }}>{noMd(i.value)}</p>
                  )}
                  {i.key === "meal" && <MealLegend date={note.note_date} childId={note.child_id} meal={i.value} />}
                  {i.key === "meal" && <MealPhotoOf date={note.note_date} />}
                  <SourceLine i={i} />
                </div>
              ))}
              {check.isError && <p className="err">챙겼다고 알리지 못했어요. 다시 눌러 주세요.</p>}
            </article>
            {note.corrected_at && <p className="small" style={{ margin: "0 4px" }}>선생님이 {kstDay(note.corrected_at) === note.note_date ? "" : `${md(kstDay(note.corrected_at))} `}{hm(note.corrected_at)}에 내용을 고쳤어요.</p>}
            {!!replies.length && (
              <section className="nreplies" aria-label="내가 보낸 답장">
                <p className="nreplies-t">내가 보낸 답장 {replies.length}</p>
                <div className="card rlist">
                  {replies.map((r) => (
                    <Link key={r.request_id} className="rrow nreply" to={`/parent/requests/${r.request_id}`}>
                      <span className="rmain"><span className="rst">{PARENT_LABEL[r.status as Status]?.label ?? "접수됨"} · {md(r.created_at.slice(0, 10))} {hm(r.created_at)}</span><span className="nreply-b">{r.body}</span></span>
                      <span className="chev">›</span>
                    </Link>
                  ))}
                </div>
              </section>
            )}
            <div className="between">
              <p className="small" style={{ margin: 0 }}>선생님이 확인하고 보낸 알림장이에요</p>
              {!past && <Link className="btn ghost" to={`/parent/buddy?note=${note.note_date}`}>선생님께 답장</Link>}
            </div>
          </>
        )}
      </main>
    </>
  );
}

function NotePhotos({ photos }: { photos: NonNullable<DailyNote["photos"]> }) {
  const [view, setView] = useState<number | null>(null);
  return (
    <>
      <div className={`nphotos n${Math.min(photos.length, 3)}`}>
        {photos.map((p, i) => (
          <button key={p.photo_id} type="button" className="nphoto" onClick={() => setView(i)} aria-label={`사진 ${i + 1} 크게 보기${p.caption ? `: ${p.caption}` : ""}`}>
            <AuthPhoto photo={p} alt={p.caption || `사진 ${i + 1}`} className="photo" fit={photos.length === 1 ? "contain" : "cover"} />
          </button>
        ))}
      </div>
      {view !== null && <PhotoZoom photos={photos.map((p) => ({ id: p.photo_id, file_url: p.file_url }))} start={view} onClose={() => setView(null)} caption={(i) => photos[i]?.caption} />}
    </>
  );
}

/** 식단·준비물이 어느 가정통신문에서 왔는지(학부모는 통신문 원문을 열 수 없어 제목만) */
function SourceLine({ i }: { i: NoteItem }) {
  const t = i.source?.type === "document" ? i.source.document_title : null;
  return t ? <p className="ev-src" style={{ margin: 0 }}>{t}에서</p> : null;
}

/** 식단에 붙은 알레르기 번호 풀이(12/29 #740). 서버가 그날 식단에 준 번호 이름만 쓰고, 없으면 쓰지 않는다 */
function MealLegend({ date, childId, meal }: { date: string; childId: string; meal: string }) {
  const legend = mealLegend(useMeals(date, date, childId).data, meal);
  return legend ? <p className="small" style={{ margin: 0 }}>{legend}</p> : null;
}

/** 그날 급식 참고 사진 1장. 누르면 크게 본다. 사진이 없거나 못 불러오면 아무것도 그리지 않는다 */
function MealPhotoOf({ date }: { date: string }) {
  const q = useMealPhoto(date);
  const [open, setOpen] = useState(false);
  if (!q.data) return null;
  const p = q.data;
  const alt = p.main_dish ? `급식 사진: ${p.main_dish}` : "급식 사진";
  return (
    <>
      <button type="button" className="nmeal" onClick={() => setOpen(true)} aria-label={`${alt} 크게 보기`}>
        <AuthPhoto photo={p} alt={alt} className="photo" />
      </button>
      {open && <PhotoZoom photos={[{ id: `meal-${p.meal_date}`, file_url: p.file_url }]} start={0} onClose={() => setOpen(false)} caption={() => (p.main_dish ? `급식 사진 · ${p.main_dish}` : "급식 사진")} />}
    </>
  );
}
