import { useSheetDrag } from "./useSheetDrag";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { createPortal } from "react-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useClassPhotos } from "@/api/classPhotos";
import { Face, LenNote, lenOf, thisWeek, useClassId, useKids } from "./media";
import { useTodayNotes } from "./NotesFlowV2";
import { partialLine, saveEach } from "./saveEach";
import { useSheetBack } from "@/components/useSheetBack";
import { Fail } from "./OnState";

/**
 * 관찰 기록 남기기 시트(v2) · 프로토타입 1211 '기록 남기기'. 12/21 성주: 어디서든 이 시트 하나로 쉽게 남긴다.
 * 홈 [+], 아이 화면(그 아이를 미리 고름), 알림장 자료 단계에서 같은 시트를 연다.
 * 오늘 기록이 없는 아이를 앞에 둔다. 여러 명을 고르면 아이마다 같은 글로 하나씩 저장한다(API가 child_id 하나만 받음).
 * 12/21 성주: 관찰 기록과 사진 올리기는 같은 느낌 → 한 시트에 탭 두 개(프로토타입처럼). 결석(출결 API 없음)·'반 전체'는 뺐다. 기록은 초안을 만드는 순간에만 들어가므로(다시 만들기에도 안 들어감) 초안이 있으면 팀 문구로 미리 알린다.
 */
type Rec = { child_id: string };

export default function RecordSheet({ preset = [], onClose, start = "rec", date }: { preset?: string[]; onClose: () => void; start?: "rec" | "photo"; date?: string }) {
  const [tab, setTab] = useState(start);
  const nav = useNavigate();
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
  /* 12/24 QA: 저장할 때마다 저장한 아이가 맨 뒤로 가서 다음 아이를 잘못 누르기 쉬웠다. 순서는 시트를 열 때 한 번만 정한다(그때 안 쓴 아이 먼저) */
  const order = useRef<string[] | null>(null);
  if (!order.current && kids.data && recs.data) order.current = [...kids.data].sort((a, b) => Number(has.has(a.id)) - Number(has.has(b.id))).map((k) => k.id);
  const rank = (id: string) => { const i = order.current?.indexOf(id) ?? -1; return i < 0 ? Number.MAX_SAFE_INTEGER : i; };
  const list = [...(kids.data ?? [])].sort((a, b) => rank(a.id) - rank(b.id));
  const drafted = (notes.data ?? []).length > 0;
  /* 이번 글로 저장된 아이 수(못 한 아이만 다시 눌러도 이어서 센다)와 못 한 아이 */
  const [total, setTotal] = useState(0);
  const [missed, setMissed] = useState<string[]>([]);
  const nameOf = (id: string) => kids.data?.find((k) => k.id === id)?.display_name ?? "아이";
  const save = useMutation({
    /* once: 단추가 잠기기 전에 두 번 눌려도 서버가 같은 글을 하나만 남긴다 */
    /* 한 아이가 실패해도 나머지는 저장한다. 저장된 아이는 고른 목록에서 빼서, 다시 누르면 못 한 아이만 저장한다 */
    mutationFn: () => saveEach(pick, (id) => api(`/api/v1/classrooms/${cls}/records`, { method: "POST", body: JSON.stringify({ child_id: id, body: text.trim(), note_date: today, once: true }) })),
    onSuccess: ({ done, failed }) => {
      const n = total + done.length;
      setMissed(failed);
      if (failed.length) { setTotal(n); setPick(failed); return; }
      setSaved(n); setTotal(0); setText(""); setPick(preset);
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ["v2-day-records"] }),
  });
  const { upload } = useClassPhotos(cls, date ?? today);
  const file = useRef<HTMLInputElement>(null);
  const [up, setUp] = useState(0);
  const [bad, setBad] = useState<{ name: string; problem: string }[]>([]);
  /* 12/22 사진 올리기(캔버스 V2T09Pick 느낌): 폰 선택 창에서 고른 뒤 시트 안에서 큰 미리보기 + 번호 격자로 고르고 [N장 올리기].
     폰 사진첩을 시트 안에 바로 띄우려면 앱 플러그인이 필요해서, 격자 맨 앞 칸 '+ 더 고르기'로 선택 창을 다시 연다 */
  const [shots, setShots] = useState<{ f: File; url: string; on: boolean }[]>([]);
  const [cur, setCur] = useState(0);
  const kept = useRef(shots); kept.current = shots;
  useEffect(() => () => kept.current.forEach((x) => URL.revokeObjectURL(x.url)), []); /* 올리지 않고 닫은 사진도 놓아준다 */
  const onList = shots.filter((x) => x.on);
  const choose = (fs: File[]) => {
    if (!fs.length) return;
    setShots((a) => {
      const room = Math.max(0, 20 - a.filter((x) => x.on).length);
      const add = fs.map((f, i) => ({ f, url: URL.createObjectURL(f), on: i < room }));
      setCur(a.length);
      return [...a, ...add];
    });
    setUp(0);
  };
  useEffect(() => { if (start === "photo") file.current?.click(); }, [start]);
  const tapShot = (i: number) => {
    setShots((a) => a.map((x, k) => {
      if (k !== i) return x;
      if (!x.on) return a.filter((y) => y.on).length < 20 ? { ...x, on: true } : x;
      return i === cur ? { ...x, on: false } : x;
    }));
    setCur(i);
  };
  const send = () => {
    const fs = onList.map((x) => x.f);
    setBad([]);
    upload.mutate(fs, { onSuccess: ({ sent, failed }) => {
      setUp((n) => n + sent);
      if (failed.length) { /* 못 올린 사진만 남겨 보여 준다. 나머지는 이미 올라갔다 */
        const left = new Set(failed.map((x) => x.file));
        shots.filter((x) => !left.has(x.f)).forEach((x) => URL.revokeObjectURL(x.url));
        setShots((a) => a.filter((x) => left.has(x.f)).map((x) => ({ ...x, on: false }))); setCur(0); setBad(failed); return;
      }
      shots.forEach((x) => URL.revokeObjectURL(x.url)); setShots([]); setCur(0); nav(`/teacher/photos${date && date !== today ? `?date=${date}` : ""}`, { replace: true }); onClose(); /* 12/23 올린 뒤엔 사진 화면(집)으로, 확인은 거기서 */ } });
  };
  const toggle = (id: string) => setPick((a) => (a.includes(id) ? a.filter((x) => x !== id) : [...a, id]));

  const sc = useSheetDrag(onClose, !!text.trim() || shots.length > 0);
  useSheetBack(true, () => { void sc.close(); }, true);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") void sc.close(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [sc.close]);
  return createPortal(
    <>
      <div className="scrim" onClick={() => void sc.close()} />
      <div className="sheet" role="dialog" aria-label={tab === "photo" ? "사진 올리기" : "기록 남기기"}style={{ maxHeight: shots.length ? "94%" : "88%", overflow: "auto" }}>
        {sc.grab}
        <div className="row" style={{ justifyContent: "space-between" }}>
          <div>
            <p className="hl dp" style={{ fontSize: 20 }}>{tab === "photo" ? "사진 올리기" : "기록 남기기"}</p>
          </div>
          <button type="button" aria-label="닫기" onClick={() => void sc.close()} style={{ fontSize: 24, lineHeight: 1, width: 36 }}>×</button>
        </div>
        <input ref={file} type="file" accept="image/jpeg,image/png,image/webp" multiple className="sr-only" aria-label="사진 고르기" onChange={(e) => { const f = Array.from(e.target.files ?? []); e.target.value = ""; choose(f); }} />
        <div className="pills" role="tablist" style={{ display: "flex", gap: 8 }}>
          {([["rec", "관찰 기록"], ["photo", "사진 올리기"]] as const).map(([k, t]) => (
            <button key={k} type="button" role="tab" aria-selected={tab === k} className="pill" onClick={() => { setTab(k); if (k === "photo" && !shots.length) file.current?.click(); }} style={{ padding: "8px 14px", borderRadius: 999, fontWeight: 700, fontSize: 14, background: tab === k ? "var(--ink)" : "var(--btn2)", color: tab === k ? "var(--card)" : "var(--blue-ink)" }}>{t}</button>
          ))}
        </div>
        {tab === "rec" ? (
          <>
        <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
          <p className="cap">기록할 아이를 골라 주세요. 여러 명을 고르면 같은 내용이 각각 저장돼요.</p>
          <span className="chip blue" role="status" style={{ flex: "none" }}>{pick.length}명 선택</span>
        </div>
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
        <label htmlFor="observation-record" className="cap" style={{ fontWeight: 700, color: "var(--ink)" }}>관찰한 일을 적어 주세요</label>
        <textarea id="observation-record" className="srch" style={{ flex: "none", minHeight: 96, padding: 12, resize: "vertical", color: "var(--ink)", fontSize: 15 }} value={text} onChange={(e) => { setText(e.target.value); setSaved(0); }} placeholder="예: 블록 탑이 무너지자 다시 쌓자고 했어요." aria-label="관찰 기록" />
        <LenNote value={text} max={500} />
        <p className="cap" role="status" style={saved ? { color: "var(--blue-ink)", fontWeight: 700 } : undefined}>{saved ? `${saved}명 저장했어요` : drafted ? "이미 만든 오늘 알림장에는 추가되지 않아요." : "보거나 들은 행동을 중심으로 적어 주세요."}</p>
        <button type="button" className="b1" style={{ flex: "none" }} disabled={!pick.length || !text.trim() || lenOf(text) > 500 || save.isPending} onClick={() => save.mutate()}>{save.isPending ? "저장하는 중" : !pick.length ? "아이를 먼저 골라 주세요" : missed.length ? `못 한 ${pick.length}명 다시 저장` : pick.length > 1 ? `${pick.length}명 기록 저장` : "기록 저장"}</button>
        {missed.length > 0 && <Fail>{partialLine(total, missed.map(nameOf))}</Fail>}
          </>
        ) : (
          <>
            {shots.length === 0 ? (
              <>
                <button type="button" onClick={() => file.current?.click()} style={{ flex: "none", height: 132, borderRadius: 16, border: "2px dashed var(--btn2)", background: "var(--card)", display: "grid", placeItems: "center", color: "var(--blue-ink)", fontWeight: 700, fontSize: 16 }}>
                  <span>+ 사진 고르기<br /><span className="cap" style={{ fontWeight: 400 }}>한 번에 20장까지</span></span>
                </button>
                <p className="cap" role="status" style={up ? { color: "var(--blue-ink)", fontWeight: 700 } : undefined}>{up ? `${up}장 올렸어요` : "보내기 전엔 가정에 보이지 않아요."}</p>
              </>
            ) : (
              <>
                <div style={{ flex: "none", position: "relative", margin: "0 -16px" }}>
                  <img src={shots[cur]?.url} alt="" style={{ width: "100%", height: 280, objectFit: "cover", display: "block", opacity: shots[cur]?.on ? 1 : 0.45 }} />
                  <span className="cnt num">{shots[cur]?.on ? `${onList.indexOf(shots[cur]) + 1} / ${onList.length}` : "빠짐"}</span>
                </div>
                <div className="row" style={{ justifyContent: "space-between", flex: "none" }}>
                  <span style={{ fontWeight: 700 }}>고른 사진</span>
                  <span className="cap num">{onList.length}장 선택 · 최대 20장</span>
                </div>
                <div className="g4" style={{ flex: "none", margin: "0 -16px" }}>
                  <button type="button" className="cell" aria-label="사진 더 고르기" onClick={() => file.current?.click()} style={{ aspectRatio: "1 / 1", background: "var(--tint)", display: "grid", placeItems: "center", color: "var(--blue-ink)", fontWeight: 700, fontSize: 13 }}>+ 더 고르기</button>
                  {shots.map((x, i) => (
                    <button key={x.url} type="button" className="cell" aria-pressed={x.on} aria-label={`사진 ${i + 1}${x.on ? " 고름" : ""}`} onClick={() => tapShot(i)} style={{ outline: i === cur ? "2px solid var(--blue)" : "none", outlineOffset: -2 }}>
                      <img className="ph" src={x.url} alt="" style={{ opacity: x.on ? 1 : 0.5 }} />
                      <span className={`sel num${x.on ? " on" : ""}`}>{x.on ? onList.indexOf(x) + 1 : ""}</span>
                    </button>
                  ))}
                </div>
                <p className="cap">올리면 얼굴 확인으로 넘어가요. 보내기 전엔 가정에 보이지 않아요.</p>
                {!!bad.length && <p className="cap" role="alert" style={{ color: "var(--danger)", fontWeight: 700 }}>{up ? `${up}장은 올렸어요. ` : ""}이 사진은 올리지 못했어요: {bad.map((x) => `${x.name}${x.problem ? ` (${x.problem})` : ""}`).join(", ")}</p>}
                <button type="button" className="b1" style={{ flex: "none", position: "sticky", bottom: 0 }} disabled={!onList.length || upload.isPending} onClick={send}>{upload.isPending ? "올리는 중이에요" : `${onList.length}장 올리기`}</button>
                {upload.isError && <Fail>사진을 올리지 못했어요. 다시 눌러 주세요.</Fail>}
              </>
            )}
          </>
        )}
      </div>
    </>,
    document.querySelector(".v2.v2-in > .scr") ?? document.body,
  );
}
