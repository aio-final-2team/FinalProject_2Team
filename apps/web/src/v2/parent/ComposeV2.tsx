/* 학부모 v2 · 글 올리기 시트. 팀 ComposeSheet와 같은 API(useCreatePost)·같은 제한·같은 안내 문구.
   12/25 성주 F15: 사진부터 고르고 글은 다음 화면에서 짧게. 사진 없이 글만 쓰는 길도 첫 화면에 둔다. 서버가 빈 글을 받지 않아 한마디는 꼭 적는다.
   다른 점: 아이 사진 화면에서 고른 사진을 미리 넣어 열 수 있다(12/22 성주: 선생님에게 받은 내 아이 사진을 쉽게 올리기). */
import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "@/api/client";
import { MAX_PHOTOS, PHOTO_TYPES, useCreatePost, type Lane } from "@/api/feed";
import { PhotoFileError } from "@/lib/photoFile";
import { useToast } from "@/components/Toast";
import { dropDraft, useDraft } from "@/lib/draft";
import { useSheetBack } from "@/components/useSheetBack";
import { Ic } from "./ParentV2Layout";
import { useDragDismiss, useSheetClose } from "./motion";
import { useOnce } from "./once";

export type Kid = { id: string; display_name: string };

export function ComposeV2({ lane, laneLabel, kids, initialFiles = [], initialKids = [], onClose }: { lane?: Lane; laneLabel: string; kids: Kid[]; initialFiles?: File[]; initialKids?: string[]; onClose: () => void }) {
  const create = useCreatePost(lane);
  const toast = useToast();
  const draft = `compose.${lane ? `${lane.kind}.${lane.id}` : "default"}`;
  const [body, setBody] = useDraft(draft);
  const [files, setFiles] = useState<File[]>(initialFiles);
  const [picked, setPicked] = useState<string[]>(initialKids);
  const [err, setErr] = useState("");
  const once = useOnce();
  /* 고른 사진이나 쓰던 글이 있으면 글 화면부터 연다(쓰던 글이 안 보여 사라진 줄 알지 않게) */
  const [step, setStep] = useState<"photo" | "write">(() => (initialFiles.length || body.trim() ? "write" : "photo"));
  const [at, setAt] = useState(0);
  const big = Math.min(at, Math.max(0, files.length - 1));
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
  /* 글 화면에서는 뒤로 가기가 사진 화면으로 */
  useSheetBack(true, () => (askDrop ? setAskDrop(false) : step === "write" && !create.isPending ? setStep("photo") : askRef.current()), true);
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
    if (next.length > files.length) setAt(files.length);
    setFiles(next);
  };
  const drop = (i: number) => { setFiles((fs) => fs.filter((_, j) => j !== i)); if (i <= at) setAt(Math.max(0, at - 1)); setErr(""); };

  const submit = () => {
    setErr("");
    create.mutate(
      { body: body.trim(), files, tags: files.map(() => picked) },
      {
        onSuccess: () => { dropDraft(draft); toast({ kind: "ok", title: "올렸어요", sub: laneLabel }); close(); },
        onError: (e) => {
          if (e instanceof PhotoFileError) { setErr(e.message); return; }
          if (e instanceof ApiError && e.status === 403) setErr("여기에는 글을 올릴 수 없어요. 내 반이나 내 원에서만 올릴 수 있어요.");
          else if (e instanceof ApiError && (e.status === 413 || e.status === 422)) setErr("글이나 사진을 올리지 못했어요. 사진은 10장까지, 한 장에 5MB까지 올릴 수 있어요.");
          else setErr("올리지 못했어요. 쓴 글과 사진은 그대로 있어요. 다시 눌러 주세요.");
        },
      },
    );
  };

  const pickFile = (label: string) => <input type="file" accept={PHOTO_TYPES.join(",")} multiple className="sr-only" aria-label={label} onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />;
  const strip = (
    <div className="cstrip" role="group" aria-label="고른 사진">
      {previews.map((u, i) => (
        <span key={u} className={`pthumb${step === "photo" && i === big ? " on" : ""}`}>
          <button type="button" className="pthumb-pic" aria-label={`사진 ${i + 1} 보기`} aria-pressed={i === big} onClick={() => setAt(i)}><img src={u} alt="" /></button>
          <em aria-hidden="true">{i + 1}</em>
          {step === "photo" && <button type="button" className="pthumb-x" aria-label={`사진 ${i + 1} 빼기`} onClick={() => drop(i)}>{Ic.x}</button>}
        </span>
      ))}
      {step === "photo" && files.length < MAX_PHOTOS && <label className="pthumb add">{Ic.plus}{pickFile("사진 더 고르기")}</label>}
    </div>
  );

  return (
    <div className={`psheet compose${closing ? " closing" : ""}`} role="dialog" aria-modal="true" aria-label="새 글">
      <button type="button" className="psheet-bg" aria-label="닫기" onClick={ask} />
      <section className="psheet-panel" ref={panel}>
        <div className="sgrab" aria-hidden="true" {...grab}><i /></div>
        <div className="chead">
          {step === "photo" ? <button type="button" className="chead-b" onClick={ask}>닫기</button> : <button type="button" className="chead-b" disabled={create.isPending} onClick={() => setStep("photo")}>{Ic.back}사진</button>}
          <h2 className="psheet-ttl">새 글</h2>
          {step === "photo"
            ? <button type="button" className="chead-b go" disabled={!files.length} onClick={() => { setErr(""); setStep("write"); }}>다음</button>
            : <button type="button" className="chead-b go" disabled={create.isPending || !body.trim()} onClick={() => once(submit)}>{create.isPending ? "올리는 중" : "올리기"}</button>}
        </div>

        {step === "photo" ? (
          files.length ? (
            <>
              <div className="cphoto-big"><img src={previews[big]} alt={`고른 사진 ${big + 1}`} />{files.length > 1 && <span>{big + 1}/{files.length}</span>}</div>
              <p className="small" style={{ margin: 0 }}>{files.length}장 골랐어요. {MAX_PHOTOS}장까지 올릴 수 있어요.</p>
              {strip}
            </>
          ) : (
            <>
              <label className="cpick">{Ic.photo}<b>사진 고르기</b><span>{MAX_PHOTOS}장까지 올릴 수 있어요</span>{pickFile("사진 고르기")}</label>
              <button type="button" className="btn ghost wide" onClick={() => { setErr(""); setStep("write"); }}>사진 없이 글만 쓰기</button>
            </>
          )
        ) : (
          <>
            {files.length > 0 && strip}
            <label className="field" style={{ display: "block" }}>
              <textarea autoFocus={!files.length} value={body} onChange={(e) => setBody(e.target.value)} maxLength={2000} rows={files.length ? 2 : 5} placeholder={files.length ? "한마디 적기" : "함께 나누고 싶은 이야기를 적어 주세요"} aria-label="내용" />
            </label>
            {files.length > 0 && !body.trim() && <p className="small" style={{ margin: "-6px 4px 0" }}>한마디를 적으면 올릴 수 있어요.</p>}
            {files.length > 0 && kids.length > 0 && (
              <div className="grp" role="group" aria-label="사진에 나온 아이">
                <p className="sec" style={{ margin: 0 }}>사진에 나온 아이</p>
                <div className="chips">
                  {kids.map((k) => { const on = picked.includes(k.id); return <button key={k.id} type="button" className={`chip${on ? " on" : ""}`} aria-pressed={on} onClick={() => setPicked((p) => (on ? p.filter((x) => x !== k.id) : [...p, k.id]))}>{k.display_name}</button>; })}
                </div>
                <p className="small" style={{ margin: 0 }}>아이 사진은 같은 반 보호자와 선생님에게만 보여요. 아이가 없는 사진은 {laneLabel}을 볼 수 있는 모두에게 보여요.</p>
              </div>
            )}
            <p className="cto"><b>올릴 곳</b><span>{laneLabel}</span></p>
          </>
        )}
        {err && <p className="err" role="alert">{err}</p>}
        {askDrop && (
          <div className="drop" role="alertdialog" aria-label="쓰던 글 지우기">
            <p>쓰던 글을 지우고 닫을까요?</p>
            <div className="row">
              <button type="button" className="btn ghost" style={{ flex: 1 }} onClick={() => setAskDrop(false)}>계속 쓰기</button>
              <button type="button" className="btn danger" style={{ flex: 1 }} onClick={() => { dropDraft(draft); close(); }}>지우고 닫기</button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
