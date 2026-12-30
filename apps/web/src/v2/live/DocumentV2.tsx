import { DocConflicts } from "@/components/DocConflicts";
import { ReadingReview } from "@/components/ReadingReview";
import { EventReview } from "@/components/EventReview";
import { MenuReview } from "@/components/MenuReview";
import { Fail, LoadFail } from "./OnState";
import { useState } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { useSession } from "@/app/session";
import { ApiError } from "@/api/client";
import { DOC_TYPE_LABEL, useDocument, useRenameDocument, useWithdrawDocument, type Chunk, type Doc } from "@/api/documents";
import { Markdown } from "@/components/Markdown";
import { MAX_DOC_TITLE, docKind, docTitle, titleFromFile } from "@/domain/docTitle";
import { allowDraftLeave } from "@/lib/draftGuard";
import AudienceCard from "./AudienceCard";
import { Back } from "./Icons";
import { Sheet } from "./ThreadActions";
import { Empty } from "./InboxV2";

/**
 * 가정통신문 원문(v2, 12/22). 데이터는 GET /documents/{id} 그대로. 팀 화면(features/teacher/DocumentPage)과 같은 뒤로 가기 규칙.
 * 원문은 카드 하나에 이어서(조각 위치 이름은 소제목), 본문 첫 줄이 제목과 같으면 숨김. 다른 자료와 다르게 적힌 곳이 있으면 맨 위에서 고른다.
 * 시키는 말처럼 보이는 문단이 든 조각(suspicious)은 접어 두고, 그 문단은 빼고 답변에 쓴다는 것을 알린다.
 */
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
  const chunks = (d?.chunks ?? []).map((c, i) => (i === 0 && d ? dropTitle(c, [d.title, docTitle(d)]) : c)).filter((c) => c.content.trim());
  return (
    <>
      <header className="hd">
        <div className="f1">
          <Link to={back.to} className="back"><Back />{back.label}</Link>
          <h1>{d ? docTitle(d) : (q.isError ? "자료를 열지 못했어요" : " ")}</h1>
          {d && <p className="sub num">{docKind(d) ?? DOC_TYPE_LABEL[d.doc_type]}{d.effective_to ? ` ~ ${md(d.effective_to)}` : ""}</p>}
          {d && <div className="row" style={{ gap: 8, marginTop: 8, flexWrap: "wrap" }}>
            {d.ingest_status === "succeeded" && (director || !!d.classroom_ids?.length) && <Rename key={d.id} d={d} />}
            {d.withdraw?.allowed && <WithdrawDocument d={d} back={`/${role}/notices`} />}
          </div>}
        </div>
      </header>
      <main className="main">
        {q.isError && <LoadFail title="자료를 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {d && !chunks.length && <Empty title="본문이 아직 없어요" sub="파일을 읽는 중이면 잠시 뒤 다시 열어 주세요." />}
        {d && <DocConflicts id={d.id} />}
        {d && <ReadingReview id={d.id} />}
        {d && <EventReview id={d.id} />}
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
  if (title === null) return <button type="button" className="btn gray sm" onClick={() => { save.reset(); setTitle(d.display_title ?? titleFromFile(d.title)); }}>제목 고치기</button>;
  const ready = !!title.trim() && !save.isPending;
  return (
    <form style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 8, width: "100%" }} onSubmit={(e) => { e.preventDefault(); if (ready) save.mutate(title.trim(), { onSuccess: () => setTitle(null) }); }}>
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


function WithdrawDocument({ d, back }: { d: Doc; back: string }) {
  const [open, setOpen] = useState(false);
  const remove = useWithdrawDocument(d.id);
  const nav = useNavigate();
  const counts = d.withdraw!;
  const together = [counts.events ? `일정 ${counts.events}개` : "", counts.closed_days ? `쉬는 날 ${counts.closed_days}일` : "", counts.menu_days ? `식단 ${counts.menu_days}일` : ""].filter(Boolean).join("·");
  return <>
    <button type="button" className="btn gray sm" onClick={() => setOpen(true)}>자료 내리기</button>
    {open && <Sheet label="자료 내리기" onClose={() => { if (!remove.isPending) setOpen(false); }}>
      <p className="hl">자료를 내릴까요?</p>
      <p>{together ? `이 자료와 ${together}${together.endsWith("일") ? "이" : "가"} 같이 빠져요.` : "이 자료가 목록과 검색에서 빠져요."} 되돌릴 수 없어요.</p>
      <p className="cap">이미 보낸 답과 알림장은 그대로예요.</p>
      <button type="button" className="btn danger" disabled={remove.isPending} onClick={() => remove.mutate(undefined, { onSuccess: () => { allowDraftLeave(); nav(back, { replace: true }); } })}>{remove.isPending ? "내리는 중이에요" : "자료 내리기"}</button>
      <button type="button" className="btn gray" disabled={remove.isPending} onClick={() => setOpen(false)}>취소</button>
      {remove.error && <Fail>{remove.error instanceof ApiError ? remove.error.message : "내리지 못했어요. 다시 눌러 주세요."}</Fail>}
    </Sheet>}
  </>;
}
