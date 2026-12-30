import { LoadFail } from "./OnState";
import { useToast } from "@/components/Toast";
import { WeekTabs } from "../WeekPlan";
import { useState } from "react";
import { useSession } from "@/app/session";
import { DOC_TYPE_LABEL, useDocuments } from "@/api/documents";
import { BEFORE_FIRST, docSpans } from "@/domain/docSpans";
import { docKind, docTitle } from "@/domain/docTitle";
import DocUploadSheet from "./DocUploadSheet";
import { thisWeek } from "./media";
import { Head, Group, Row } from "./MoreParts";

/* ── 가정통신문: 원 자료를 올리는 단 한 곳(12/21 성주). 원 일정·식단표는 여기 올린 자료에서 채워지고 보기만 한다.
   목록 = 자료 목록 API(GET documents), 올리기 = 팀 자료 올리기 시트(POST documents, 다른 자료와 다르게 적힌 곳은 올린 뒤 고른다) ── */
const DOC_ORDER = ["notice", "schedule", "menu", "policy"] as const;
export function NoticesV2() {
  const { user, role } = useSession();
  const director = role === "director"; /* 원장님은 현황의 '올린 자료'에서 온다. 목록과 원문은 선생님과 같은 화면 */
  const docs = useDocuments(true);
  const [up, setUp] = useState(false);
  const toast = useToast();
  const [more, setMore] = useState(false);
  const [kind, setKind] = useState("all");
  /* 선생님은 식단표 파일을 식단표 화면의 '식단표 원문'에서 본다(12/29 성주: 두 곳에 나오지 않게). 원장님은 식단표 화면이 없어 여기 그대로 */
  const kinds = DOC_ORDER.filter((t) => director || t !== "menu");
  const active = (docs.data ?? []).filter((d) => (DOC_ORDER as readonly string[]).includes(d.doc_type) && d.status === "active");
  /* 다르게 적힌 자료는 식단표라도 맨 위에서 알리고, 아래 묶음에는 다시 넣지 않는다 */
  const asking = active.filter((d) => d.open_conflicts);
  const list = active.filter((d) => !d.open_conflicts && (kinds as readonly string[]).includes(d.doc_type));
  const shown = list.filter((d) => kind === "all" || d.doc_type === kind);
  return (
    <>
      <Head title={director ? "올린 자료" : "가정통신문"} {...(director && { back: "현황", to: "/director/overview" })} right={<button type="button" className="btn sm" onClick={() => setUp(true)}>자료 올리기</button>} />
      <main className="main">
        {asking.length > 0 && (
          <Group title="다른 자료와 다르게 적힌 자료">
            <section className="card flush"><div className="list">
              {asking.map((d) => <Row key={d.id} t={docTitle(d)} m={docKind(d)} to={`/${role}/class/${d.id}?from=notices`} />)}
            </div></section>
          </Group>
        )}
        <WeekTabs items={[{ k: "all", label: "전체" }, ...kinds.map((t) => ({ k: t, label: DOC_TYPE_LABEL[t] }))]} value={kind} onPick={setKind} />
        {/* 12/29 성주: 이번 주 → 다음 주 → 이전. 학부모 화면과 같은 묶음 */}
        {docSpans(shown, thisWeek().today).map(({ key, label, rows }) => {
          const open = more || key !== "before" || rows.length <= BEFORE_FIRST;
          return (
            <Group key={key} title={label}>
              <section className="card flush"><div className="list">
                {(open ? rows : rows.slice(0, BEFORE_FIRST)).map((d) => <Row key={d.id} t={docTitle(d)} m={docKind(d)} to={`/${role}/class/${d.id}?from=notices`} />)}
                {!open && <button type="button" className="li" style={{ justifyContent: "center", color: "var(--blue)", fontWeight: 700, fontSize: 14 }} onClick={() => setMore(true)}>{rows.length - BEFORE_FIRST}개 더 보기</button>}
              </div></section>
            </Group>
          );
        })}
        {docs.isSuccess && active.length > 0 && shown.length === 0 && (kind !== "all" || !asking.length) && <p className="cap">{DOC_TYPE_LABEL[kind]} 자료가 없어요</p>}
        {docs.isSuccess && active.length === 0 && <p className="cap">올린 자료가 없어요</p>}
        {docs.isError && <LoadFail title="자료를 불러오지 못했어요" onRetry={() => void docs.refetch()} />}
      </main>
      {up && <DocUploadSheet classroomId={user?.classroom_ids[0]} noClass={!director && !user?.classroom_ids[0]} onClose={() => setUp(false)} onDone={(m) => { setUp(false); toast({ kind: "ok", title: !director && m.startsWith(DOC_TYPE_LABEL.menu) ? `${m}. 식단표 화면에서 볼 수 있어요.` : m }); }} />}
    </>
  );
}
