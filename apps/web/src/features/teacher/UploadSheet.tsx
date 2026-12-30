import { DocConflicts } from "@/components/DocConflicts";
import { ReadingReview } from "@/components/ReadingReview";
import { EventReview } from "@/components/EventReview";
import { MenuReview } from "@/components/MenuReview";
import { useRef, useState } from "react";
import { ApiError } from "@/api/client";
import { DOC_FILE_RE, DOC_FILE_TYPES, DOC_FILE_HINT, DOC_IMAGE_RE, fitDocument, DOC_TYPE_LABEL, MAX_DOC_BYTES, VISIBILITY_LABEL, useUploadDocument, type Doc } from "@/api/documents";
import { PrimaryButton, SubButton } from "@/components/Dock";
import { SameFile } from "@/components/SameFile";
import { Sheet } from "@/components/Sheet";
import { useToast } from "@/components/Toast";
import { MAX_DOC_TITLE, titleFromFile } from "@/domain/docTitle";
import { ro } from "@/domain/wording";

const TYPES = ["notice", "menu", "schedule", "policy"] as const;

/**
 * 자료 올리기 (API 27). 통신문·식단표·일정·운영 규정을 PDF·워드·한글(hwpx·hwp)·글 파일로 올린다. 올리면 서버가 조각으로 나눠 읽고,
 * 읽지 못하면 실패로 알려 준다. 담임은 우리 반 자료로, 원장은 원 전체 자료로 올라간다.
 */
export function UploadSheet({ open, onClose, classroomId }: { open: boolean; onClose: () => void; classroomId?: string }) {
  const up = useUploadDocument();
  const [uploaded, setUploaded] = useState<string>();
  const [same, setSame] = useState<Doc>();
  const toast = useToast();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [type, setType] = useState<(typeof TYPES)[number]>("notice");
  const [vis, setVis] = useState("all");
  const [from, setFrom] = useState("");
  const [err, setErr] = useState("");
  const selection = useRef(0);

  const pick = async (f: File | undefined) => {
    if (!f) return;
    const picked = ++selection.current;
    setFile(null); setErr("");
    if (!DOC_FILE_RE.test(f.name)) return setErr(DOC_FILE_HINT);
    if (DOC_IMAGE_RE.test(f.name)) {
      try { f = await fitDocument(f); }
      catch (e) { if (picked === selection.current) setErr((e as Error).message); return; }
    }
    if (picked !== selection.current) return;
    if (f.size > MAX_DOC_BYTES) return setErr("파일은 2MB까지 올릴 수 있어요");
    setErr(""); setFile(f); setTitle(titleFromFile(f.name));
  };
  const close = () => { selection.current++; setFile(null); setErr(""); setUploaded(undefined); setSame(undefined); onClose(); };
  const submit = () =>
    file &&
    up.mutate(
      { file, display_title: title.trim(), doc_type: type, visibility: vis, classroom_ids: classroomId ? [classroomId] : [], effective_from: from },
      {
        onSuccess: (d) => {
          if (d.existed) return setSame(d);
          if (d.ingest_status === "failed") toast({ kind: "error", title: "자료를 읽지 못했어요", sub: d.error?.message || "파일이 열리는지 확인해 주세요" });
          else toast({ kind: "ok", title: "자료를 올렸어요", sub: `${DOC_TYPE_LABEL[d.doc_type] ?? "자료"}${ro(DOC_TYPE_LABEL[d.doc_type] ?? "자료")} 올렸어요` });
          if (d.menu_review || d.event_review || d.comparison) setUploaded(d.id);
          else if (d.ingest_status !== "failed") close();
        },
        onError: (e) => toast({ kind: "error", title: e instanceof ApiError && (e.status === 413 || e.status === 422) ? "자료를 올리지 못했어요" : "올리지 못했어요", sub: e instanceof ApiError && (e.status === 413 || e.status === 422) ? "파일 크기와 날짜를 확인해 주세요" : "연결을 확인하고 다시 눌러 주세요" }),
      },
    );

  if (same) return <Sheet open={open} onClose={close} title="자료 올리기"><SameFile doc={same} role={classroomId ? "teacher" : "director"} onLeave={close} /></Sheet>;

  if (uploaded) return (
    <Sheet open={open} onClose={close} title="자료 올리기">
      <DocConflicts id={uploaded} /><ReadingReview id={uploaded} /><EventReview id={uploaded} /><MenuReview id={uploaded} /><button type="button" className="w-full p-3" onClick={close}>완료</button>
    </Sheet>
  );

  return (
    <Sheet open={open} onClose={close} title="자료 올리기">
      <p className="text-footnote text-ink2">{classroomId ? "우리 반 자료로 올라가요" : "원 전체 자료로 올라가요"}. 올리면 내용을 읽어 두어요.</p>
      <p className="text-footnote text-ink2">{DOC_FILE_HINT}</p>
      <label className="inline-flex h-12 cursor-pointer items-center justify-center rounded-md bg-tint px-4 text-callout font-semibold text-accent-ink active:scale-[.97]">
        {file ? file.name : "자료 파일 고르기"}
        <input type="file" accept={DOC_FILE_TYPES} className="sr-only" onChange={(e) => { pick(e.target.files?.[0]); e.target.value = ""; }} />
      </label>
      {file && (
        <label className="grid gap-1.5">
          <span className="text-footnote font-semibold">제목</span>
          <input value={title} maxLength={MAX_DOC_TITLE} onChange={(e) => setTitle(e.target.value)} placeholder="예: 재롱잔치 안내" className="h-12 rounded-md border-[1.5px] border-line bg-card px-3 text-body outline-none focus:border-accent focus:shadow-[0_0_0_3px_var(--tint)]" />
          <span className="text-footnote text-ink2">{title.trim() ? "선생님·원장님·학부모 화면에 이 제목으로 보여요" : "제목을 적으면 올릴 수 있어요"}</span>
        </label>
      )}
      <div className="grid gap-2" role="radiogroup" aria-label="자료 종류">
        <span className="text-footnote font-semibold">종류</span>
        <div className="flex flex-wrap gap-2">
          {TYPES.map((t) => <button key={t} type="button" role="radio" aria-checked={type === t} onClick={() => setType(t)} className={`h-9 rounded-full border px-3 text-footnote font-semibold ${type === t ? "border-accent bg-tint text-accent-ink" : "border-sep bg-card"}`}>{DOC_TYPE_LABEL[t]}</button>)}
        </div>
      </div>
      <div className="grid gap-2" role="radiogroup" aria-label="공개 범위">
        <span className="text-footnote font-semibold">누가 볼 수 있나요</span>
        <div className="flex flex-wrap gap-2">
          {Object.entries(VISIBILITY_LABEL).map(([k, v]) => <button key={k} type="button" role="radio" aria-checked={vis === k} onClick={() => setVis(k)} className={`h-9 rounded-full border px-3 text-footnote font-semibold ${vis === k ? "border-accent bg-tint text-accent-ink" : "border-sep bg-card"}`}>{v}</button>)}
        </div>
      </div>
      <label className="grid gap-1.5">
        <span className="text-footnote font-semibold">적용 시작일</span>
        <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} className="h-12 rounded-md border-[1.5px] border-line bg-card px-3 text-body outline-none focus:border-accent focus:shadow-[0_0_0_3px_var(--tint)]" />
      </label>
        <p className="text-footnote text-ink2">적용 시작일은 자료를 쓸 날짜예요. 공개 예약이 아니에요. 올리면 고른 공개 범위에 바로 보여요.</p>
      {!from && <p className="text-footnote text-ink2">언제부터 쓸 자료인지 골라 주세요</p>}
      {err && <p role="alert" className="text-footnote font-medium text-danger">{err}</p>}
      <div className="grid grid-cols-[1fr_2fr] gap-2">
        <SubButton tone="gray" className="h-[52px]" onClick={close}>닫기</SubButton>
        <PrimaryButton loading={up.isPending} disabled={!file || !title.trim() || !from} onClick={submit}>올리기</PrimaryButton>
      </div>
    </Sheet>
  );
}
