/* 학부모 v2 · 글 올리기 시트. 팀 ComposeSheet와 같은 API(useCreatePost)·같은 제한·같은 안내 문구.
   다른 점: 아이 앨범에서 고른 사진을 미리 넣어 열 수 있다(12/22 성주: 선생님에게 받은 내 아이 사진을 쉽게 올리기). */
import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "@/api/client";
import { MAX_PHOTOS, PHOTO_TYPES, useCreatePost, type Lane } from "@/api/feed";
import { PhotoFileError } from "@/lib/photoFile";
import { useToast } from "@/components/Toast";
import { dropDraft, useDraft } from "@/lib/draft";
import { useSheetBack } from "@/components/useSheetBack";
import { Ic } from "./ParentV2Layout";
import { useDragDismiss, useSheetClose } from "./motion";

export type Kid = { id: string; display_name: string };

export function ComposeV2({ lane, laneLabel, kids, initialFiles = [], initialKids = [], onClose }: { lane?: Lane; laneLabel: string; kids: Kid[]; initialFiles?: File[]; initialKids?: string[]; onClose: () => void }) {
  const create = useCreatePost(lane);
  const toast = useToast();
  const draft = `compose.${lane ? `${lane.kind}.${lane.id}` : "default"}`;
  const [body, setBody] = useDraft(draft);
  const [files, setFiles] = useState<File[]>(initialFiles);
  const [picked, setPicked] = useState<string[]>(initialKids);
  const [err, setErr] = useState("");
  const [askDrop, setAskDrop] = useState(false);
  const { closing, close } = useSheetClose(onClose);
  /* 쓰던 글이 있으면 바로 닫지 않고 한 번 묻는다. 손잡이로 끌어내릴 때도 같다(12/24 #740) */
  const dirty = body.trim() !== "" || files.length !== initialFiles.length;
  const { panel, grab } = useDragDismiss(() => (dirty ? (setAskDrop(true), false) : close()));
  const ask = () => (dirty ? setAskDrop(true) : close());
  const previews = useMemo(() => files.map((f) => URL.createObjectURL(f)), [files]);
  useEffect(() => () => previews.forEach((u) => URL.revokeObjectURL(u)), [previews]);
  const askRef = useRef(ask);
  askRef.current = ask;
  /* 휴대폰 뒤로 가기: 화면을 나가지 않고, 쓰던 글이 있으면 묻는 창을 먼저 띄운다(묻는 중에 또 누르면 그 창만 닫는다) */
  useSheetBack(true, () => (askDrop ? setAskDrop(false) : askRef.current()), true);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") askRef.current(); };
    addEventListener("keydown", esc);
    return () => removeEventListener("keydown", esc);
  }, []);

  const addFiles = (list: FileList | null) => {
    if (!list) return;
    const next = [...files];
    for (const f of Array.from(list)) {
      if (!PHOTO_TYPES.includes(f.type)) { setErr("사진은 jpg, png, webp만 올릴 수 있어요"); continue; }
      if (next.length >= MAX_PHOTOS) { setErr(`사진은 ${MAX_PHOTOS}장까지 올릴 수 있어요`); break; }
      next.push(f);
      setErr("");
    }
    setFiles(next);
  };

  const submit = () =>
    create.mutate(
      { body: body.trim(), files, tags: files.map(() => picked) },
      {
        onSuccess: () => { dropDraft(draft); toast({ kind: "ok", title: "올렸어요", sub: laneLabel }); close(); },
        onError: (e) => {
          if (e instanceof PhotoFileError) { setErr(e.message); return; }
          if (e instanceof ApiError && e.status === 403) setErr("여기에는 글을 올릴 수 없어요. 내 반이나 내 원에서만 올릴 수 있어요.");
          else if (e instanceof ApiError && (e.status === 413 || e.status === 422)) setErr("글이나 사진을 올리지 못했어요. 사진은 10장까지, 한 장에 5MB까지 올릴 수 있어요.");
          else setErr("올리지 못했어요. 연결을 확인하고 다시 눌러 주세요.");
        },
      },
    );

  return (
    <div className={`psheet${closing ? " closing" : ""}`} role="dialog" aria-modal="true" aria-label="글 올리기">
      <button type="button" className="psheet-bg" aria-label="닫기" onClick={ask} />
      <section className="psheet-panel" ref={panel}>
        <div className="sgrab" aria-hidden="true" {...grab}><i /></div>
        <div className="between"><h2 className="psheet-ttl">글 올리기</h2><span className="small">{laneLabel}에 올라가요</span></div>
        <label className="field" style={{ display: "block" }}>
          <textarea autoFocus value={body} onChange={(e) => setBody(e.target.value)} maxLength={2000} rows={4} placeholder="함께 나누고 싶은 이야기를 적어 주세요" aria-label="내용" />
        </label>
        <div className="grp">
          <p className="sec" style={{ margin: 0 }}>사진 {files.length > 0 && `${files.length}/${MAX_PHOTOS}`}</p>
          <div className="row" style={{ gap: 10, overflowX: "auto", overflowY: "hidden", padding: "8px 8px 2px 0" }}>
            {previews.map((u, i) => (
              <span key={u} className="pthumb">
                <img src={u} alt={`고른 사진 ${i + 1}`} />
                <button type="button" aria-label={`사진 ${i + 1} 빼기`} onClick={() => setFiles((fs) => fs.filter((_, j) => j !== i))}>{Ic.x}</button>
              </span>
            ))}
            {files.length < MAX_PHOTOS && (
              <label className="pthumb add">
                {Ic.plus}
                <input type="file" accept={PHOTO_TYPES.join(",")} multiple className="sr-only" aria-label="사진 고르기" onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
              </label>
            )}
          </div>
        </div>
        {files.length > 0 && kids.length > 0 && (
          <div className="grp" role="group" aria-label="사진에 나온 아이">
            <p className="sec" style={{ margin: 0 }}>사진에 나온 아이</p>
            <div className="chips">
              {kids.map((k) => { const on = picked.includes(k.id); return <button key={k.id} type="button" className={`chip${on ? " on" : ""}`} aria-pressed={on} onClick={() => setPicked((p) => (on ? p.filter((x) => x !== k.id) : [...p, k.id]))}>{k.display_name}</button>; })}
            </div>
            <p className="small" style={{ margin: 0 }}>아이 사진은 같은 반 보호자와 선생님에게만 보여요. 아이가 없는 사진은 {laneLabel}을 볼 수 있는 모두에게 보여요.</p>
          </div>
        )}
        {err && <p className="err" role="alert">{err}</p>}
        {askDrop ? (
          <div className="drop" role="alertdialog" aria-label="쓰던 글 지우기">
            <p>쓰던 글을 지우고 닫을까요?</p>
            <div className="row">
              <button type="button" className="btn ghost" style={{ flex: 1 }} onClick={() => setAskDrop(false)}>계속 쓰기</button>
              <button type="button" className="btn danger" style={{ flex: 1 }} onClick={() => { dropDraft(draft); close(); }}>지우고 닫기</button>
            </div>
          </div>
        ) : (
        <div className="row">
          <button type="button" className="btn ghost" style={{ flex: 1 }} onClick={ask}>닫기</button>
          <button type="button" className="btn primary" style={{ flex: 1 }} disabled={create.isPending || !body.trim()} onClick={submit}>{create.isPending ? "올리는 중" : "올리기"}</button>
        </div>
        )}
      </section>
    </div>
  );
}
