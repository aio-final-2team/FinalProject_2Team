import { useSheetDrag } from "./useSheetDrag";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { useStaffReviews } from "@/api/reviews";
import type { NoteItem } from "@/domain/notes";
import { Back } from "./Icons";
import { NotePreview } from "./SentNotesV2";
import { useClassId } from "./media";
import { useSheetBack } from "@/components/useSheetBack";

/**
 * 알림장 정정 후보(12/23). 보낸 뒤 활동을 더하면(POST /daily-notes/revisions) 서버가 아이별로 '비공개 정정 후보'를 만들고
 * 확인을 기다리는 일(GET /staff/reviews, source_kind=daily_note_revision)에 올린다. 보낸 알림장은 그대로다.
 * 이 화면: 후보 본문(GET /daily-notes/revisions/{review_id}) → [정정해서 보내기] = POST /daily-notes/{id}/correct + 확인,
 * [보낸 대로 두기] = 확인만(POST /staff/reviews/{id}/decisions confirm). 자동으로 보내지 않는다.
 */
type Revision = { version: number; daily_note_id: string; content: { items: NoteItem[] } };

export default function RevisionV2() {
  const { reviewId = "" } = useParams();
  const qc = useQueryClient();
  const { list, decide } = useStaffReviews();
  const review = list.data?.find((r) => r.id === reviewId);
  const rev = useQuery({ queryKey: ["note-revision", reviewId], retry: false, queryFn: () => api<Revision>(`/api/v1/daily-notes/revisions/${reviewId}`) });
  const [done, setDone] = useState("");
  const [err, setErr] = useState("");
  const confirm = () => new Promise<void>((ok, no) => {
    if (!review?.allowed_actions.includes("confirm")) return ok();
    decide.mutate({ id: review.id, version: review.version, action: "confirm" }, { onSuccess: () => ok(), onError: no });
  });
  /* 409면 최신 후보와 확인 목록을 새로 불러온다(30초 동안 옛 판 번호를 써서 다시 눌러도 막힌다). 서버가 준 이유는 그대로 보인다 */
  const failed = (e: unknown, fallback: string) => {
    if (e instanceof ApiError && e.status === 409) {
      void qc.invalidateQueries({ queryKey: ["note-revision", reviewId] }); void list.refetch();
      setErr(`${e.message} 최신 내용을 새로 불러왔어요.`);
    } else setErr(e instanceof ApiError && e.status < 500 && e.message ? e.message : fallback);
  };
  const [sentOnly, setSentOnly] = useState(false); /* 정정은 보냈는데 확인 표시만 못 남긴 때 */
  const send = useMutation({
    mutationFn: async () => {
      const r = rev.data!;
      if (!sentOnly) await api(`/api/v1/daily-notes/${r.daily_note_id}/correct`, {
        method: "POST",
        body: JSON.stringify({ version: r.version, reason_text: "보낸 뒤 더한 활동을 넣었어요", content: { items: r.content.items.map(({ key, label, value, source }) => ({ key, label, value, source })) } }),
      });
      setSentOnly(true);
      try { await confirm(); } catch (e) { throw Object.assign(new Error("confirm"), { cause: e }); }
    },
    onSuccess: () => { setDone("정정한 알림장을 보냈어요. 보호자에게 정정 알림이 가요."); void qc.invalidateQueries({ queryKey: ["notes"] }); },
    onError: (e) => {
      void qc.invalidateQueries({ queryKey: ["notes"] });
      /* 정정은 이미 나갔다. 보내지 못했다고 하면 다시 눌러 두 번 정정한다 */
      if (e instanceof Error && e.message === "confirm") setErr("정정한 알림장은 보냈어요. 확인 표시만 남기지 못했어요. 다시 누르면 확인만 남겨요.");
      else failed(e, "보내지 못했어요. 잠시 뒤 다시 눌러 주세요.");
    },
  });
  const keep = useMutation({
    mutationFn: confirm,
    onSuccess: () => setDone("보낸 알림장을 그대로 두었어요."),
    onError: (e) => failed(e, "저장하지 못했어요. 잠시 뒤 다시 눌러 주세요."),
  });
  const busy = send.isPending || keep.isPending;
  const who = review?.child_name ?? "";

  return (
    <>
      <header className="hd">
        <div className="f1">
          <Link to="/teacher/checks" className="back"><Back />확인을 기다리는 일</Link>
          <h1>{who ? `${who} 알림장 정정` : "알림장 정정"}</h1>
          <p className="sub">{done ? "처리했어요" : rev.isError ? "" : "보낸 알림장은 아직 그대로예요"}</p>
        </div>
      </header>
      <main className="main">
        {!rev.isError && <section className="card" aria-label="AI가 한 일" style={{ gap: 6 }}>
          <div className="row" style={{ gap: 10, alignItems: "flex-start" }}>
            <img src="/v2/on.svg" alt="" style={{ width: 26, height: 26, flex: "none" }} />
            <div className="f1" style={{ minWidth: 0 }}>
              <p className="hl">{done || "보낸 뒤 더한 활동으로 고친 알림장이에요"}</p>
              {!done && <p className="fn" style={{ marginTop: 2 }}>AI가 쓴 정정 후보예요. 정정해서 보내기를 눌러야 보호자에게 가요.</p>}
            </div>
          </div>
        </section>}
        {rev.isError ? (
          <p className="cap">정정 후보를 불러오지 못했어요. 이미 처리했거나 다른 담당일 수 있어요.</p>
        ) : rev.data ? (
          <>
            <p className="gt" style={{ fontSize: 16 }}>{send.isSuccess ? "보낸 내용" : "정정 후보"}</p>
            <NotePreview note={{ content: rev.data.content, photos: [] }} />
            <Link to={`/teacher/notes/${rev.data.daily_note_id}`} className="fn" style={{ color: "var(--blue-ink)", fontWeight: 700 }}>보낸 알림장 보기 ›</Link>
          </>
        ) : null}
        {err && <p role="alert" className="fn" style={{ color: "var(--danger)", fontWeight: 700 }}>{err}</p>}
      </main>
      {rev.data && !done && (
        <div className="bbar" style={{ display: "grid", gridTemplateColumns: "1fr 1.4fr", gap: 8 }}>
          <button type="button" className="btn" style={{ height: 52, fontSize: 16 }} disabled={busy || sentOnly} onClick={() => { setErr(""); keep.mutate(); }}>보낸 대로 두기</button>
          <button type="button" className="b1" disabled={busy} onClick={() => { setErr(""); send.mutate(); }}>{send.isPending ? "보내는 중" : sentOnly ? "확인 남기기" : "정정해서 보내기"}</button>
        </div>
      )}
    </>
  );
}

/** 보낸 알림장 목록(오늘)에서: 보낸 뒤 활동 더하기 → 서버가 아이별 정정 후보를 만든다(POST /daily-notes/revisions) */
export function AddAfterSend({ date, onClose }: { date: string; onClose: () => void }) {
  const cls = useClassId();
  const [text, setText] = useState("");
  const [msg, setMsg] = useState("");
  useSheetBack(true, onClose); /* 휴대폰 뒤로 가기는 이 시트만 닫는다 */
  const [fail, setFail] = useState("");
  const add = useMutation({
    mutationFn: () => api("/api/v1/daily-notes/revisions", { method: "POST", body: JSON.stringify({ classroom_id: cls, note_date: date, activities: text.trim(), supplies: "" }) }),
    onSuccess: () => setMsg("아이별 정정 후보를 만들고 있어요. 다 되면 확인할 일에 올라와요."),
    /* 실패하면 쓴 글을 지우지 않고 서버가 준 이유를 보인다(다시 누를 수 있게) */
    onError: (e) => setFail(e instanceof ApiError && e.status < 500 && e.message ? e.message : "보내지 못했어요. 잠시 뒤 다시 눌러 주세요."),
  });
  const sc = useSheetDrag(onClose, !!text.trim() && !add.isSuccess);
  return (
    <>
      <div className="scrim" onClick={() => void sc.close()} />
      <div className="sheet" role="dialog" aria-label="보낸 뒤 활동 더하기">
        {sc.grab}
        <div className="row" style={{ alignItems: "center" }}>
          <p className="hl dp f1" style={{ fontSize: 19 }}>보낸 뒤 활동 더하기</p>
          <button type="button" aria-label="닫기" onClick={() => void sc.close()} style={{ fontSize: 24, width: 36 }}>×</button>
        </div>
        <p className="fn">더한 내용으로 AI가 아이별 정정 후보를 써요. 보낸 알림장은 선생님이 확인하기 전까지 그대로예요.</p>
        {msg ? <p className="hl" role="status">{msg}</p> : (
          <>
            <textarea value={text} onChange={(e) => setText(e.target.value.slice(0, 2000))} rows={4} placeholder="예: 오후에 강당에서 공 굴리기 놀이를 했어요" style={{ width: "100%", borderRadius: 12, padding: 12, boxShadow: "inset 0 0 0 1px var(--line)", fontSize: 15, resize: "none" }} />
            {fail && <p role="alert" className="fn" style={{ color: "var(--danger)", fontWeight: 700 }}>{fail}</p>}
            <button type="button" className="b1" disabled={!text.trim() || add.isPending} onClick={() => { setFail(""); add.mutate(); }}>{add.isPending ? "보내는 중" : "정정 후보 만들기"}</button>
          </>
        )}
      </div>
    </>
  );
}
