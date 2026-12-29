import { MenuReview } from "@/components/MenuReview";
import { useSheetDrag } from "./useSheetDrag";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ApiError } from "@/api/client";
import { DOC_FILE_RE, DOC_FILE_TYPES, DOC_TYPE_LABEL, MAX_DOC_BYTES, VISIBILITY_LABEL, useUploadDocument, type Doc } from "@/api/documents";
import { MAX_DOC_TITLE, titleFromFile } from "@/domain/docTitle";
import { dateLabel } from "@/domain/notes";
import { useSheetBack } from "@/components/useSheetBack";
import AudienceCard from "./AudienceCard";
import { Fail } from "./OnState";

/**
 * 자료 올리기(v2 생김새). 동작·문구는 팀 UploadSheet(features/teacher, API 27)와 같다:
 * 자료 파일(글·PDF·워드·한글 hwpx·hwp, 2MB)을 올리고, 다른 자료와 날짜가 다르면 서버가 conflict_pending으로 게시를 보류한다.
 */
const TYPES = ["notice", "schedule", "menu", "policy"] as const;
const conflictValue = (v: string) => v.split("~").map((p) => (/^\d{4}-\d{2}-\d{2}$/.test(p) ? dateLabel(p) : p)).join(" ~ ");

function Choice<T extends string>({ label, items, value, onPick }: { label: string; items: [T, string][]; value: T; onPick: (v: T) => void }) {
  return (
    <div role="radiogroup" aria-label={label} style={{ display: "grid", gap: 8 }}>
      <p className="cap" style={{ fontWeight: 700 }}>{label}</p>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
        {items.map(([k, t]) => (
          <button key={k} type="button" role="radio" aria-checked={value === k} onClick={() => onPick(k)}
            style={{ height: 36, padding: "0 14px", borderRadius: 999, fontWeight: 700, fontSize: 14, background: value === k ? "var(--ink)" : "var(--btn2)", color: value === k ? "var(--card)" : "var(--blue-ink)" }}>{t}</button>
        ))}
      </div>
    </div>
  );
}

export default function DocUploadSheet({ classroomId, onClose, onDone }: { classroomId?: string; onClose: () => void; onDone: (msg: string) => void }) {
  const up = useUploadDocument();
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [type, setType] = useState<(typeof TYPES)[number]>("notice");
  const [vis, setVis] = useState("all");
  /* 서버가 꼭 받는 날짜다(effective_from). 오늘로 채워 두면 확인하지 않고 올리기 쉬워 비워 두고 고르게 한다 */
  const [from, setFrom] = useState("");
  const [err, setErr] = useState("");
  const [held, setHeld] = useState<Doc | null>(null);
  const [uploaded, setUploaded] = useState<Doc | null>(null);

  const sc = useSheetDrag(onClose, !!file && !uploaded);
  useSheetBack(true, () => { void sc.close(); }, true);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") void sc.close(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [sc.close]);
  const pick = (f: File | undefined) => {
    if (!f) return;
    if (f.size > MAX_DOC_BYTES) return setErr("파일은 2MB까지 올릴 수 있어요");
    if (!DOC_FILE_RE.test(f.name)) return setErr("PDF·워드(docx)·한글(hwpx, hwp)·글(md, txt) 파일만 올릴 수 있어요");
    setErr(""); setHeld(null); setFile(f); setTitle(titleFromFile(f.name));
  };
  const submit = () => file && up.mutate(
    { file, display_title: title.trim(), doc_type: type, visibility: vis, classroom_ids: classroomId ? [classroomId] : [], effective_from: from },
    {
      onSuccess: (d) => {
        if (d.status === "conflict_pending") { setHeld(d); setFile(null); return; }
        if (d.ingest_status === "failed") { setErr(d.error?.message || "자료를 읽지 못했어요. 파일이 열리는지 확인해 주세요"); return; }
        setUploaded(d); /* 올린 뒤 바로 문장별 대상을 확인할 수 있게 한다 */
      },
      onError: (e) => setErr(e instanceof ApiError && (e.status === 413 || e.status === 422) ? "자료를 올리지 못했어요. 파일 크기와 날짜를 확인해 주세요" : "올리지 못했어요. 연결을 확인하고 다시 눌러 주세요"),
    },
  );
  const dateConflict = held?.conflicts?.some((c) => c.kind === "date");

  return createPortal(
    <>
      <div className="scrim" onClick={() => void sc.close()} />
      <div className="sheet" role="dialog" aria-label="자료 올리기" style={{ maxHeight: "88%", overflow: "auto" }}>
        {sc.grab}
        <div className="row" style={{ justifyContent: "space-between" }}>
          <p className="hl dp" style={{ fontSize: 20 }}>자료 올리기</p>
          <button type="button" aria-label="닫기" onClick={() => void sc.close()} style={{ fontSize: 24, lineHeight: 1, width: 36 }}>×</button>
        </div>
        {uploaded ? (
          <>
            <p className="m">{DOC_TYPE_LABEL[uploaded.doc_type] ?? "자료"}로 올렸어요.</p>
            <MenuReview id={uploaded.id} />
            <AudienceCard id={uploaded.id} classroomIds={uploaded.classroom_ids} autoSuggest />
            <button type="button" className="b1" style={{ flex: "none" }} onClick={() => onDone(`${DOC_TYPE_LABEL[uploaded.doc_type] ?? "자료"}로 올렸어요`)}>완료</button>
          </>
        ) : (
          <>
        {held && (
          <div role="alert" style={{ flex: "none", display: "grid", gap: 6, padding: 14, borderRadius: 14, background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }}>
            <p className="t" style={{ fontWeight: 700, color: "var(--danger)" }}>게시가 보류됐어요</p>
            <p className="m" style={{ wordBreak: "keep-all" }}>다른 자료와 {dateConflict ? "날짜가" : "내용이"} 달라요. 고친 파일을 다시 올려 주세요.</p>
            {held.conflicts?.map((c, i) => (
              <p key={i} className="m" style={{ color: "var(--ink)", wordBreak: "keep-all" }}>
                {c.label && <b style={{ display: "block" }}>{c.label}</b>}
                {c.value && <span style={{ display: "block" }}>올린 자료 · {conflictValue(c.value)}</span>}
                {c.other_value && <span style={{ display: "block" }}>{c.other_document_title || "기존 자료"} · {conflictValue(c.other_value)}</span>}
              </p>
            ))}
          </div>
        )}
        <p className="cap">{classroomId ? "우리 반 자료로 올라가요" : "원 전체 자료로 올라가요"}</p>
        <input ref={input} type="file" accept={DOC_FILE_TYPES} className="sr-only" aria-label="자료 파일 고르기" onChange={(e) => { pick(e.target.files?.[0]); e.target.value = ""; }} />
        <button type="button" onClick={() => input.current?.click()} style={{ flex: "none", height: 56, borderRadius: 14, border: "2px dashed var(--btn2)", background: "var(--card)", color: "var(--blue-ink)", fontWeight: 700, fontSize: 15 }}>
          {file ? file.name : "+ 자료 파일 고르기 (PDF, 워드, 한글, 글)"}
        </button>
        {file && (
          <label style={{ display: "grid", gap: 8 }}>
            <span className="cap" style={{ fontWeight: 700 }}>제목</span>
            <input value={title} maxLength={MAX_DOC_TITLE} onChange={(e) => setTitle(e.target.value)} placeholder="예: 재롱잔치 안내" className="srch" style={{ flex: "none", height: 48, padding: "0 14px", color: "var(--ink)", fontSize: 15 }} />
            <span className="cap">{title.trim() ? "선생님·원장님·학부모 화면에 이 제목으로 보여요." : "제목을 적으면 올릴 수 있어요."}</span>
          </label>
        )}
        <Choice label="종류" items={TYPES.map((t) => [t, DOC_TYPE_LABEL[t]] as [typeof t, string])} value={type} onPick={setType} />
        <Choice label="누가 볼 수 있나요" items={Object.entries(VISIBILITY_LABEL) as [string, string][]} value={vis} onPick={setVis} />
        <label style={{ display: "grid", gap: 8 }}>
          <span className="cap" style={{ fontWeight: 700 }}>적용 시작일</span>
          <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} className="srch" style={{ flex: "none", height: 48, padding: "0 14px", color: "var(--ink)", fontSize: 15 }} />
        </label>
        {file && !from && <p className="cap">적용 시작일을 고르면 올릴 수 있어요.</p>}
        <button type="button" className="b1" style={{ flex: "none" }} disabled={!file || !title.trim() || !from || up.isPending} onClick={submit}>{up.isPending ? "올리는 중이에요" : "올리기"}</button>
        {err && <Fail>{err}</Fail>}
          </>
        )}
      </div>
    </>,
    document.querySelector(".v2.v2-in > .scr") ?? document.body,
  );
}
