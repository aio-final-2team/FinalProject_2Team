import { WeekMeals } from "./WeekMeals";
import { Link } from "react-router";
import { DOC_TYPE_LABEL, useDocuments } from "@/api/documents";
import { BackTop, Ic } from "./ParentV2Layout";
import { md } from "./data";
import { BState } from "./BState";

/** 가정통신문·식단표 목록(12/28). GET /documents가 학부모에게는 우리 아이가 볼 수 있는 통신문·식단표만 준다. 누르면 원문(NoticeV2) */
export default function DocsV2() {
  const docs = useDocuments();
  const items = [...(docs.data ?? [])].sort((a, b) => b.effective_from.localeCompare(a.effective_from));
  return (
    <>
      <BackTop to="/parent/all" label="전체" title="가정통신문·식단표" />
      <main className="body">
        <WeekMeals />
        {docs.isPending ? <div className="skel" /> : docs.isError ? (
          <BState face="sorry"><h3>가정통신문·식단표를 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => void docs.refetch()}>다시 불러오기</button></BState>
        ) : items.length === 0 ? (
          <BState face="guide"><h3>아직 올라온 가정통신문·식단표가 없어요</h3></BState>
        ) : (
          <div className="card flush">
            <div className="list">
              {items.map((d) => (
                <Link key={d.id} className="li" to={`/parent/notice/${d.id}?from=docs`}>
                  <span className="ibx" aria-hidden="true">{Ic.news}</span>
                  <div className="grow"><p className="t">{d.title}</p><p className="d">{DOC_TYPE_LABEL[d.doc_type] ?? "자료"} · {md(d.effective_from)}부터</p></div>
                  <span className="chv" aria-hidden="true">{Ic.chev}</span>
                </Link>
              ))}
            </div>
          </div>
        )}
      </main>
    </>
  );
}
