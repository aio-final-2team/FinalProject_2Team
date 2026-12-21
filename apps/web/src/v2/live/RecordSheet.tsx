import { useRef, useState } from "react";
import { Link } from "react-router";
import { createPortal } from "react-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useClassPhotos } from "@/api/classPhotos";
import { Face, thisWeek, useClassId, useKids } from "./media";
import { useTodayNotes } from "./NotesFlowV2";

/**
 * 관찰 기록 남기기 시트(v2) · 프로토타입 1211 '기록 남기기'. 12/21 성주: 어디서든 이 시트 하나로 쉽게 남긴다.
 * 홈 [+], 아이 화면(그 아이를 미리 고름), 알림장 자료 단계에서 같은 시트를 연다.
 * 오늘 기록이 없는 아이를 앞에 둔다. 여러 명을 고르면 아이마다 같은 글로 하나씩 저장한다(API가 child_id 하나만 받음).
 * 12/21 성주: 관찰 기록과 사진 올리기는 같은 느낌 → 한 시트에 탭 두 개(프로토타입처럼). 결석(출결 API 없음)·'반 전체'는 뺐다. 기록은 초안을 만드는 순간에만 들어가므로(다시 만들기에도 안 들어감) 초안이 있으면 팀 문구로 미리 알린다.
 */
type Rec = { child_id: string };

export default function RecordSheet({ preset = [], onClose, start = "rec" }: { preset?: string[]; onClose: () => void; start?: "rec" | "photo" }) {
  const [tab, setTab] = useState(start);
  const cls = useClassId();
  const { today } = thisWeek();
  const qc = useQueryClient();
  const kids = useKids();
  const notes = useTodayNotes();
  const recs = useQuery({ queryKey: ["v2-day-records", cls, today], queryFn: () => api<{ items: Rec[] }>(`/api/v1/classrooms/${cls}/records?date=${today}`).then((r) => r.items) });
  const [pick, setPick] = useState<string[]>(preset);
  const [text, setText] = useState("");
  const [saved, setSaved] = useState(0);
  const has = new Set((recs.data ?? []).map((r) => r.child_id));
  const list = [...(kids.data ?? [])].sort((a, b) => Number(has.has(a.id)) - Number(has.has(b.id)));
  const drafted = (notes.data ?? []).length > 0;
  const save = useMutation({
    mutationFn: async () => { for (const id of pick) await api(`/api/v1/classrooms/${cls}/records`, { method: "POST", body: JSON.stringify({ child_id: id, body: text.trim(), note_date: today }) }); },
    onSuccess: () => { setSaved(pick.length); setText(""); setPick(preset); void qc.invalidateQueries({ queryKey: ["v2-day-records"] }); },
  });
  const { day, upload } = useClassPhotos(cls, today);
  const file = useRef<HTMLInputElement>(null);
  const [up, setUp] = useState(0);
  const choose = (fs: File[]) => { const f = fs.slice(0, 20); if (f.length) upload.mutate(f, { onSuccess: () => setUp((n) => n + f.length) }); };
  const toggle = (id: string) => setPick((a) => (a.includes(id) ? a.filter((x) => x !== id) : [...a, id]));

  return createPortal(
    <>
      <div className="scrim" onClick={onClose} />
      <div className="sheet" role="dialog" aria-label="기록 남기기" style={{ maxHeight: "88%", overflow: "auto" }}>
        <span className="grab" />
        <div className="row" style={{ justifyContent: "space-between" }}>
          <p className="hl dp" style={{ fontSize: 20 }}>기록 남기기</p>
          <button type="button" aria-label="닫기" onClick={onClose} style={{ fontSize: 24, lineHeight: 1, width: 36 }}>×</button>
        </div>
        <div className="pills" role="tablist" style={{ display: "flex", gap: 8 }}>
          {([["rec", "관찰 기록"], ["photo", "사진 올리기"]] as const).map(([k, t]) => (
            <button key={k} type="button" role="tab" aria-selected={tab === k} className="pill" onClick={() => setTab(k)} style={{ padding: "8px 14px", borderRadius: 999, fontWeight: 700, fontSize: 14, background: tab === k ? "var(--ink)" : "var(--btn2)", color: tab === k ? "var(--card)" : "var(--blue-ink)" }}>{t}</button>
          ))}
        </div>
        {tab === "rec" ? (
          <>
        <p className="cap">여러 명 고를 수 있어요</p>
        <div style={{ flex: "none", display: "grid", gridTemplateColumns: "repeat(5,1fr)", gap: "8px 4px" }}>
          {list.map((k) => {
            const on = pick.includes(k.id);
            return (
              <button key={k.id} type="button" aria-pressed={on} onClick={() => toggle(k.id)} style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 3 }}>
                <span style={{ borderRadius: "50%", padding: 2, boxShadow: on ? "0 0 0 2px var(--blue)" : "none" }}><Face name={k.display_name} photo={k.profile_photo} size={40} /></span>
                <span style={{ fontSize: 13, fontWeight: on ? 700 : 500, color: on ? "var(--blue-ink)" : "var(--ink)" }}>{k.display_name}</span>
                {!has.has(k.id) && <span style={{ fontSize: 11, color: "var(--blue)" }}>기록 없음</span>}
              </button>
            );
          })}
        </div>
        <textarea className="srch" style={{ flex: "none", minHeight: 80, padding: 12, resize: "vertical", color: "var(--ink)", fontSize: 15 }} maxLength={500} value={text} onChange={(e) => { setText(e.target.value); setSaved(0); }} placeholder="예: 탑 무너짐, 다시 쌓자고 함" aria-label="기록" />
        <p className="cap" role="status" style={saved ? { color: "var(--blue-ink)", fontWeight: 700 } : undefined}>{saved ? `${saved}명 저장했어요` : drafted ? "이미 만든 오늘 알림장에는 들어가지 않아요." : "짧게 적어도 AI가 다듬어요."}</p>
        <button type="button" className="b1" style={{ flex: "none" }} disabled={!pick.length || !text.trim() || save.isPending} onClick={() => save.mutate()}>{save.isPending ? "저장하는 중" : pick.length > 1 ? `${pick.length}명 기록 저장` : "기록 저장"}</button>
          </>
        ) : (
          <>
            <input ref={file} type="file" accept="image/jpeg,image/png,image/webp" multiple className="sr-only" aria-label="사진 고르기" onChange={(e) => { const f = Array.from(e.target.files ?? []); e.target.value = ""; choose(f); }} />
            <button type="button" onClick={() => file.current?.click()} disabled={upload.isPending} style={{ flex: "none", height: 132, borderRadius: 16, border: "2px dashed var(--btn2)", background: "var(--card)", display: "grid", placeItems: "center", color: "var(--blue-ink)", fontWeight: 700, fontSize: 16 }}>
              {upload.isPending ? "올리는 중이에요" : <span>+ 사진 고르기<br /><span className="cap" style={{ fontWeight: 400 }}>한 번에 20장까지</span></span>}
            </button>
            <p className="cap" role="status" style={up ? { color: "var(--blue-ink)", fontWeight: 700 } : undefined}>{up ? `${up}장 올렸어요` : "보내기 전엔 가정에 보이지 않아요."}</p>
            <Link to="/teacher/photos" className="btn" style={{ flex: "none", height: 48 }} onClick={onClose}>오늘 사진 보기{day.data?.items.length ? ` · ${day.data.items.length}장` : ""}</Link>
          </>
        )}
      </div>
    </>,
    document.querySelector(".v2.v2-in > .scr") ?? document.body,
  );
}
