import { LoadFail } from "./OnState";
import { useState } from "react";
import { Link } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { useStaffReviews, type ReviewAction, type StaffReview } from "@/api/reviews";
import { ACTION, original, reasonText, title } from "@/features/reviews/ReviewsPage";
import { MissingHint } from "@/features/notes/MissingFields";
import { Chev } from "./Icons";
import { Empty } from "./InboxV2";

/**
 * 확인을 기다리는 일 목록(12/21 받은함 탭 → 12/22 홈 'AI가 확인을 기다리고 있어요'로 옮김). 데이터·버튼은 팀 검토함과 같다(GET /staff/reviews, POST decisions).
 * 받은함 '보호자 요청' 탭 = 보호자가 보낸 것, 'AI 요청' 탭 = AI가 사람 확인을 넘긴 것. 여기서 누르는 버튼은 보호자에게 아무것도 보내지 않는다.
 * 한 줄 = 업무 · 사유. 정정 후보는 누르면 바로 정정 화면으로, 그 밖의 일은 펼쳐서 확인한다.
 */
export default function ReviewsV2() {
  const { list, decide } = useStaffReviews();
  const qc = useQueryClient();
  const [open, setOpen] = useState<string>();
  const [done, setDone] = useState<string>();
  const [last, setLast] = useState<string>();
  const [consult, setConsult] = useState<string>(); // 방금 확인한 상담. 시간 확정은 그 글에서 이어서 한다
  const rows = (list.data ?? []).filter((r) => r.target.source_kind !== "daily_note_revision")
    .sort((a, b) => Number(!!b.allowed_actions.length) - Number(!!a.allowed_actions.length));

  /* 보류가 남은 검토는 확인을 남겨도 목록에서 빠지지 않는다(서버 규칙). 눌리지 않은 것처럼 보이지 않게 알린다 */
  const stays = rows.some((r) => r.id === last);

  function act(r: StaffReview, action: ReviewAction) {
    const card = r.kind === "consult_slots" ? r.target.card_id ?? undefined : undefined;
    setConsult(undefined);
    decide.mutate({ id: r.id, version: r.version, action, consultCard: card }, {
      onSuccess: () => { setDone(ACTION[action].done); setLast(r.id); setOpen(undefined); if (card) void qc.invalidateQueries({ queryKey: ["v2-card", card] }); if (action === "confirm") setConsult(card); },
      onError: () => { setLast(undefined); setDone("처리하지 못했어요. 다시 불러온 뒤 확인해 주세요."); },
    });
  }

  if (list.isError) return <LoadFail title="확인할 일을 불러오지 못했어요" onRetry={() => void list.refetch()} />;
  const next = consult && <Link to={`/teacher/inbox/${consult}`} className="btn sm pri" style={{ alignSelf: "flex-start", marginBottom: 8 }}>상담 이어서 보기</Link>;
  if (list.isSuccess && !rows.length) return <><Empty title="AI가 확인을 기다리는 일이 없어요" sub={done} />{next}</>;
  return (
    <>
      <p className="fn" style={{ padding: "0 0 8px" }}>{done ?? "보호자에게는 보내지 않아요. 확인만 남겨요."}{done && stays ? ". 아직 풀리지 않은 것이 있어 목록에 남아 있어요. 원래 화면에서 이어서 처리해 주세요." : ""}</p>
      {next}
      <section className="card flush">
        <div className="list">
          {rows.map((r) => {
            const on = open === r.id;
            const rev = r.target.source_kind === "daily_note_revision"; /* 12/23 알림장 정정 후보: 판단은 정정 화면에서 */
            const go = rev ? null : original("teacher", r);
            const eventLine = r.event_check?.conflicts.map((conflict) => {
              if (conflict.kind === "weekday" && conflict.date && conflict.written && conflict.weekday) {
                return `${conflict.date}: 통신문에는 ${conflict.written}요일, 실제는 ${conflict.weekday}요일이에요.`;
              }
              if (conflict.kind === "date" && conflict.dates?.length) {
                return `일정 자료의 날짜가 달라요: ${conflict.dates.join(", ")}`;
              }
              return "통신문의 날짜를 확인해 주세요.";
            }).filter(Boolean).join(" · ");
            const rowContent = <>
              <div className="f1" style={{ minWidth: 0 }}>
                <p className="t">{rev ? `${r.child_name ?? ""} 알림장 정정`.trim() : r.child_name ? `${r.child_name} 보호자` : title(r, undefined)}</p>
                {r.request_preview && <p className="m" style={{ color: "var(--ink)", fontSize: 14, marginTop: 4 }}>{r.request_preview}</p>}
                <p className="m" style={{ color: r.request_preview ? "var(--ink2)" : "var(--ink)", fontSize: 14, marginTop: 4 }}>{rev ? "보낸 알림장 정정안을 확인해 주세요"
                  : r.kind === "daily_note" && /^H3\b/.test(r.reason) ? [r.reason_note?.trim() ? reasonText({ reason: "", reason_note: r.reason_note }) : "", "알림장 초안의 준비물과 행사 날짜를 확인해 주세요."].filter(Boolean).join(" ")
                  : reasonText(r)}</p>
                {r.event_check && <p className="cap" style={{ marginTop: 4 }}>{r.event_check.document_title}{eventLine ? ` · ${eventLine}` : " · 날짜 확인 필요"}</p>}
              </div>
              {!r.allowed_actions.length && <span style={{ fontSize: 13, fontWeight: 700, color: "var(--ink3)", whiteSpace: "nowrap", marginTop: 3 }}>다른 담당</span>}
              {(!rev || !!r.allowed_actions.length) && <span className="chev" style={{ marginTop: 2, transform: on && !rev ? "rotate(90deg)" : undefined }}><Chev /></span>}
            </>;
            return (
              <div key={r.id}>
                {rev
                  ? r.allowed_actions.length
                    ? <Link to={`/teacher/notes/revisions/${r.id}`} className="li" style={{ width: "100%", alignItems: "flex-start", paddingBlock: 12, color: "inherit", textDecoration: "none" }}>{rowContent}</Link>
                    : <div className="li" style={{ alignItems: "flex-start", paddingBlock: 12 }}>{rowContent}</div>
                  : <button type="button" className="li" aria-expanded={on} onClick={() => setOpen(on ? undefined : r.id)} style={{ width: "100%", alignItems: "flex-start", paddingBlock: 12, textAlign: "left" }}>{rowContent}</button>}
                {!rev && on && (
                  <div style={{ display: "flex", flexDirection: "column", gap: 10, padding: "0 16px 14px" }}>
                    {r.target.work_type === "consult_prep" && <MissingHint fields={r.missing_fields} consultation />}
                    {r.preparation && ([["이전 상담", r.preparation.summaries], ["요즘 관찰", r.preparation.observations]] as const).map(([name, rows]) => rows.length > 0 && (
                      <div key={name}><p className="cap" style={{ fontWeight: 700 }}>{name}</p><ul style={{ margin: 0, paddingLeft: 18, fontSize: 14, lineHeight: 1.55 }}>{rows.map((x, i) => <li key={i} style={{ whiteSpace: "pre-line", overflowWrap: "anywhere" }}>{x}</li>)}</ul></div>
                    ))}
                    {go && <Link to={go.to.startsWith("/teacher/inbox/") ? `${go.to}${go.to.includes("?") ? "&" : "?"}from=ai` : go.to} style={{ color: "var(--blue)", fontWeight: 700, fontSize: 14 }}>{go.label} ›</Link>}
                    {r.allowed_actions.length ? (
                      <div style={{ display: "flex", gap: 8 }}>
                        {/* 상담을 이어 만들 수 있으면 그 단추가 먼저: '검토 확인'을 먼저 누르면 후속 요청을 만들 수 없게 된다 */}
                        {r.allowed_actions.filter((a) => Object.hasOwn(ACTION, a)).sort((a, b) => Number(b === "create_followup") - Number(a === "create_followup")).map((a, i) => (
                          <button key={a} type="button" className={`btn sm f1 ${i === 0 ? "pri" : "gray"}`} disabled={decide.isPending || list.isFetching} onClick={() => act(r, a)}>
                            {a === "create_followup" ? "후속 요청" : ACTION[a].label}
                          </button>
                        ))}
                      </div>
                    ) : <p className="fn">다른 담당자가 확인할 차례예요.</p>}
                    {r.allowed_actions.includes("create_followup") && <p className="fn">확인만 하면 후속 요청은 만들 수 없어요</p>}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </section>
    </>
  );
}
