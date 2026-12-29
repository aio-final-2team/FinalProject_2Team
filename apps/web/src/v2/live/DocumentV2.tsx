import { MenuReview } from "@/components/MenuReview";
import { Fail, LoadFail } from "./OnState";
import { useState } from "react";
import { Link, useLocation, useParams, useSearchParams } from "react-router";
import { useSession } from "@/app/session";
import { ApiError } from "@/api/client";
import { DOC_TYPE_LABEL, useDocument, useRenameDocument, type Chunk, type Doc } from "@/api/documents";
import { Markdown } from "@/components/Markdown";
import { MAX_DOC_TITLE, docKind, docTitle, titleFromFile } from "@/domain/docTitle";
import { dateLabel } from "@/domain/notes";
import AudienceCard from "./AudienceCard";
import { Back } from "./Icons";
import { Empty } from "./InboxV2";

/**
 * 가정통신문 원문(v2, 12/22). 데이터는 GET /documents/{id} 그대로. 팀 화면(features/teacher/DocumentPage)과 같은 뒤로 가기 규칙.
 * 원문은 카드 하나에 이어서(조각 위치 이름은 소제목), 본문 첫 줄이 제목과 같으면 숨김. 게시 보류면 맨 위에 달라진 날짜.
 * 시키는 말처럼 보이는 문단이 든 조각(suspicious)은 접어 두고, 그 문단은 빼고 답변에 쓴다는 것을 알린다.
 */
const conflictValue = (v: string) => v.split("~").map((p) => (/^\d{4}-\d{2}-\d{2}$/.test(p) ? dateLabel(p) : p)).join(" ~ ");
const md = (iso: string) => `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}`;

export default function DocumentV2() {
  const { id } = useParams();
  const { role } = useSession();
  const director = role === "director";
  const list = director ? "올린 자료" : "가정통신문";
  const calendarDate = (useLocation().state as { calendarDate?: string } | null)?.calendarDate;
  const fromNotices = useSearchParams()[0].get("from") === "notices";
  const q = useDocument(id);
  const d = q.data;
  const back = fromNotices || (director && !calendarDate) ? { to: `/${role}/notices`, label: list } : calendarDate || d?.doc_type === "notice"
    ? { to: calendarDate ? `/${role}/calendar?date=${encodeURIComponent(calendarDate)}` : `/${role}/calendar`, label: "원 일정" }
    : { to: "/teacher/class", label: "식단표" };
  const held = d?.status === "conflict_pending";
  const chunks = (d?.chunks ?? []).map((c, i) => (i === 0 && d ? dropTitle(c, [d.title, docTitle(d)]) : c)).filter((c) => c.content.trim());
  return (
    <>
      <header className="hd">
        <div className="f1">
          <Link to={back.to} className="back"><Back />{back.label}</Link>
          <h1>{d ? docTitle(d) : (q.isError ? "자료를 열지 못했어요" : " ")}</h1>
          {d && <p className="sub num">{docKind(d) ?? DOC_TYPE_LABEL[d.doc_type]}{d.effective_to ? ` ~ ${md(d.effective_to)}` : ""}</p>}
          {d && d.ingest_status === "succeeded" && (director || !!d.classroom_ids?.length) && <Rename key={d.id} d={d} />}
        </div>
      </header>
      <main className="main">
        {held && (
          <section className="card" role="alert" style={{ gap: 6 }}>
            <p className="t" style={{ fontWeight: 700, color: "var(--danger)" }}>게시 보류 · 다른 자료와 날짜가 달라요</p>
            {d.conflicts?.map((c, i) => (
              <p key={i} className="m" style={{ color: "var(--ink)", wordBreak: "keep-all" }}>
                {c.label && <b style={{ display: "block" }}>{c.label}</b>}
                {c.value && <span style={{ display: "block" }}>이 자료 · {conflictValue(c.value)}</span>}
                {c.other_value && <span style={{ display: "block" }}>{c.other_document_title || "기존 자료"} · {conflictValue(c.other_value)}</span>}
              </p>
            ))}
            <p className="cap">고친 파일을 {list}에서 다시 올려 주세요.</p>
          </section>
        )}
        {q.isError && <LoadFail title="자료를 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {d && !chunks.length && <Empty title="본문이 아직 없어요" sub="파일을 읽는 중이면 잠시 뒤 다시 열어 주세요." />}
        {d?.menu_review && <MenuReview id={d.id} />}
        {d && d.ingest_status === "succeeded" && <AudienceCard id={d.id} classroomIds={d.classroom_ids} />}
        {chunks.length > 0 && (
          <section className="card" style={{ gap: 14 }}>
            {chunks.map((c) => <Part key={c.index} c={c} />)}
          </section>
        )}
      </main>
    </>
  );
}

/** 공통 제목 고치기(12/29). 전에 올린 자료도 여기서 제목을 붙인다. 원 전체 자료는 원장만(서버와 같은 규칙) */
function Rename({ d }: { d: Doc }) {
  const save = useRenameDocument(d.id);
  const [title, setTitle] = useState<string | null>(null);
  if (title === null) return <button type="button" className="btn gray sm" style={{ marginTop: 8 }} onClick={() => { save.reset(); setTitle(d.display_title ?? titleFromFile(d.title)); }}>제목 고치기</button>;
  const ready = !!title.trim() && !save.isPending;
  return (
    <form style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 8, marginTop: 8 }} onSubmit={(e) => { e.preventDefault(); if (ready) save.mutate(title.trim(), { onSuccess: () => setTitle(null) }); }}>
      <input autoFocus className="field" style={{ minWidth: 0 }} aria-label="제목" maxLength={MAX_DOC_TITLE} value={title} onChange={(e) => setTitle(e.target.value)} />
      <div className="row" style={{ gap: 8 }}>
        <button type="submit" className="btn sm" disabled={!ready}>{save.isPending ? "저장하는 중이에요" : "저장"}</button>
        <button type="button" className="btn gray sm" onClick={() => setTitle(null)}>취소</button>
      </div>
      {save.error && <Fail>{(save.error instanceof ApiError && save.error.message) || "제목을 저장하지 못했어요. 다시 눌러 주세요."}</Fail>}
    </form>
  );
}

/** 첫 조각이 '## 제목'으로 시작하면 머리 줄을 뺀다(화면 제목과 겹침) */
function dropTitle(c: Chunk, titles: string[]): Chunk {
  const [first, ...rest] = c.content.trimStart().split("\n");
  return titles.includes(first.replace(/^#+\s*/, "").trim()) ? { ...c, content: rest.join("\n").trim() } : c;
}

function Part({ c }: { c: Chunk }) {
  const [open, setOpen] = useState(!c.suspicious);
  const showLoc = c.location && c.location !== "본문" && !/^\d+\s*쪽$/.test(c.location) && !c.content.trimStart().startsWith("#");
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 6 }}>
      {c.suspicious && (
        <div style={{ display: "grid", gap: 4, padding: 12, borderRadius: 12, background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }}>
          <p className="t" style={{ fontWeight: 700, color: "var(--danger)" }}>확인이 필요한 부분이에요</p>
          <p className="cap">AI에게 시키는 말처럼 보이는 문단이 있어요. 그 문단은 빼고 답변에 써요.</p>
          <button type="button" className="btn gray sm" style={{ justifySelf: "start" }} aria-expanded={open} onClick={() => setOpen((v) => !v)}>{open ? "내용 접기" : "내용 보기"}</button>
        </div>
      )}
      {open && (
        <>
          {showLoc && <p className="t" style={{ fontWeight: 700 }}>{c.location}</p>}
          <div className="doc-md" style={{ fontSize: 15, lineHeight: 1.65, color: "var(--ink)" }}><Markdown text={c.content} /></div>
        </>
      )}
    </div>
  );
}
