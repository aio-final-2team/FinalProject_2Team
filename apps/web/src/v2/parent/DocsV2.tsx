import { Link } from "react-router";
import { useState } from "react";
import { DOC_TYPE_LABEL, useDocuments } from "@/api/documents";
import { addDays, mondayOf } from "@/api/meals";
import { kstDate } from "@/api/staff";
import { docKind, docTitle } from "@/domain/docTitle";
import { BackTop, Ic } from "./ParentV2Layout";
import { BState } from "./BState";
import { md } from "./data";
import { WeekTabs } from "../WeekPlan";

const DOC_ORDER = ["notice", "schedule", "menu", "policy"];

/** 가정통신문 목록(12/28). 식단은 식단표 화면(WeekMeals)에서 본다. GET /documents가 학부모에게는 우리 아이가 볼 수 있는 통신문·식단표만 준다. 누르면 원문(NoticeV2).
    선생님 가정통신문(NoticesV2)과 같은 정렬: 적용 시작일 최신순, 다음 주·이번 주·지난주로 나눔(12/21 성주, 학부모도 12/29에 맞춤) */
export default function DocsV2() {
  const docs = useDocuments();
  const [kind, setKind] = useState("all");
  const [more, setMore] = useState(false);
  const mon = mondayOf(kstDate()), last = addDays(mon, -7), next = addDays(mon, 7), later = addDays(mon, 14);
  const items = [...(docs.data ?? [])].sort((a, b) => b.effective_from.localeCompare(a.effective_from));
  const kinds = DOC_ORDER.filter((t) => items.some((d) => d.doc_type === t));
  const shown = items.filter((d) => kind === "all" || d.doc_type === kind);
  const spans: [string, (d: string) => boolean][] = [
    ["그 뒤", (d) => d >= later],
    [`다음 주 (${md(next)}~${md(addDays(later, -1))})`, (d) => d >= next && d < later],
    [`이번 주 (${md(mon)}~${md(addDays(next, -1))})`, (d) => d >= mon && d < next],
    [`지난주 (${md(last)}~${md(addDays(mon, -1))})`, (d) => d >= last && d < mon],
    ["그 전", (d) => d < last],
  ];
  return (
    <>
      <BackTop to="/parent/all" label="전체" title="가정통신문" />
      <main className="body">
        {docs.isPending ? <div className="skel" /> : docs.isError ? (
          <BState face="sorry"><h3>가정통신문을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => void docs.refetch()}>다시 불러오기</button></BState>
        ) : items.length === 0 ? (
          <BState face="guide"><h3>아직 올라온 자료가 없어요</h3></BState>
        ) : (
          <>
            {kinds.length > 1 && <WeekTabs label="자료 종류" value={kind} onPick={setKind} items={[{ k: "all", label: "전체" }, ...kinds.map((k) => ({ k, label: DOC_TYPE_LABEL[k] ?? "자료" }))]} />}
            {spans.map(([label, has]) => {
              const rows = shown.filter((d) => has(d.effective_from));
              const cut = label === "그 전" && !more && rows.length > 3;
              return rows.length > 0 && (
                <section key={label} className="pweek">
                  <p className="pweek-t">{label}</p>
                  <div className="card flush">
                    <div className="list">
                      {(cut ? rows.slice(0, 3) : rows).map((d) => (
                        <Link key={d.id} className="li" to={`/parent/notice/${d.id}?from=docs`}>
                          <span className="ibx" aria-hidden="true">{Ic.news}</span>
                          <div className="grow"><p className="t">{docTitle(d)}</p>{docKind(d) && <p className="d">{docKind(d)}</p>}</div>
                          <span className="chv" aria-hidden="true">{Ic.chev}</span>
                        </Link>
                      ))}
                      {cut && <button type="button" className="li" style={{ justifyContent: "center", color: "var(--now-ink)", fontWeight: 700, fontSize: 14 }} onClick={() => setMore(true)}>{rows.length - 3}개 더 보기</button>}
                    </div>
                  </div>
                </section>
              );
            })}
          </>
        )}
      </main>
    </>
  );
}
