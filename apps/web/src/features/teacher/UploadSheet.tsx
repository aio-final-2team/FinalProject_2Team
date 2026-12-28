import { MenuReview } from "@/components/MenuReview";
import { useState } from "react";
import { ApiError } from "@/api/client";
import { DOC_FILE_RE, DOC_FILE_TYPES, DOC_TYPE_LABEL, MAX_DOC_BYTES, VISIBILITY_LABEL, useUploadDocument, type Doc } from "@/api/documents";
import { PrimaryButton, SubButton } from "@/components/Dock";
import { Sheet } from "@/components/Sheet";
import { useToast } from "@/components/Toast";
import { MAX_DOC_TITLE, titleFromFile } from "@/domain/docTitle";
import { dateLabel } from "@/domain/notes";

const TYPES = ["notice", "menu", "schedule", "policy"] as const;

function conflictValue(value: string) {
  return value.split("~").map((part) => /^\d{4}-\d{2}-\d{2}$/.test(part) ? dateLabel(part) : part).join(" ~ ");
}

/**
 * 자료 올리기 (API 27). 통신문·식단표·일정·운영 규정을 PDF·워드·한글(hwpx)·글 파일로 올린다. 올리면 서버가 조각으로 나눠 읽고,
 * 읽지 못하면 실패로 알려 준다. 담임은 우리 반 자료로, 원장은 원 전체 자료로 올라간다.
 */
export function UploadSheet({ open, onClose, classroomId }: { open: boolean; onClose: () => void; classroomId?: string }) {
  const up = useUploadDocument();
  const [uploaded, setUploaded] = useState<string>();
  const toast = useToast();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [type, setType] = useState<(typeof TYPES)[number]>("notice");
  const [vis, setVis] = useState("all");
  const [from, setFrom] = useState("");
  const [err, setErr] = useState("");
  const [held, setHeld] = useState<Doc | null>(null);

  const pick = (f: File | undefined) => {
    if (!f) return;
    if (f.size > MAX_DOC_BYTES) return setErr("파일은 2MB까지 올릴 수 있어요");
    if (/\.hwp$/i.test(f.name)) return setErr("한글에서 hwpx나 PDF로 저장해 올려 주세요");
    if (!DOC_FILE_RE.test(f.name)) return setErr("PDF·워드(docx)·한글(hwpx)·글(md, txt) 파일만 올릴 수 있어요");
    setErr(""); setHeld(null); setFile(f); setTitle(titleFromFile(f.name));
  };
  const close = () => { setFile(null); setErr(""); setHeld(null); setUploaded(undefined); onClose(); };
  const submit = () =>
    file &&
    up.mutate(
      { file, display_title: title.trim(), doc_type: type, visibility: vis, classroom_ids: classroomId ? [classroomId] : [], effective_from: from },
      {
        onSuccess: (d) => {
          if (d.status === "conflict_pending") {
            setHeld(d);
            setFile(null);
            return;
          }
          if (d.ingest_status === "failed") toast({ kind: "error", title: "자료를 읽지 못했어요", sub: d.error?.message || "파일이 열리는지 확인해 주세요" });
          else toast({ kind: "ok", title: "자료를 올렸어요", sub: `${DOC_TYPE_LABEL[d.doc_type] ?? "자료"}로 올렸어요` });
          if (d.menu_review) setUploaded(d.id);
          else if (d.ingest_status !== "failed") close();
        },
        onError: (e) => toast({ kind: "error", title: e instanceof ApiError && (e.status === 413 || e.status === 422) ? "자료를 올리지 못했어요" : "올리지 못했어요", sub: e instanceof ApiError && (e.status === 413 || e.status === 422) ? "파일 크기와 날짜를 확인해 주세요" : "연결을 확인하고 다시 눌러 주세요" }),
      },
    );

  if (uploaded) return (
    <Sheet open={open} onClose={close} title="자료 올리기">
      <MenuReview id={uploaded} /><button type="button" className="w-full p-3" onClick={close}>완료</button>
    </Sheet>
  );
  const dateConflict = held?.conflicts?.some((conflict) => conflict.kind === "date");

  return (
    <Sheet open={open} onClose={close} title="자료 올리기">
      {held && (
        <div role="alert" className="grid gap-2 rounded-md border border-sep bg-fill px-3 py-3">
          <p className="font-semibold text-ink">게시가 보류됐어요</p>
          <p className="break-keep text-footnote text-ink2">
            다른 자료와 {dateConflict ? "날짜가" : "내용이"} 달라 아직 게시되지 않았어요. 원 자료와 비교한 뒤 수정한 파일을 올려 주세요.
          </p>
          {!!held.conflicts?.length && (
            <ul className="grid gap-2 text-footnote text-ink">
              {held.conflicts.map((conflict, index) => (
                <li key={index} className="break-keep">
                  {conflict.label && <b className="block">{conflict.label}</b>}
                  {conflict.value && <span className="block">올린 자료 · {conflictValue(conflict.value)}</span>}
                  {conflict.other_value && <span className="block">{conflict.other_document_title || "기존 자료"} · {conflictValue(conflict.other_value)}</span>}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <p className="text-footnote text-ink2">{classroomId ? "우리 반 자료로 올라가요" : "원 전체 자료로 올라가요"}. 올리면 내용을 읽어 두어요.</p>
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
      {!from && <p className="text-footnote text-ink2">언제부터 쓸 자료인지 골라 주세요</p>}
      {err && <p role="alert" className="text-footnote font-medium text-danger">{err}</p>}
      <div className="grid grid-cols-[1fr_2fr] gap-2">
        <SubButton tone="gray" className="h-[52px]" onClick={close}>닫기</SubButton>
        <PrimaryButton loading={up.isPending} disabled={!file || !title.trim() || !from} onClick={submit}>올리기</PrimaryButton>
      </div>
    </Sheet>
  );
}
