import { DOC_TYPE_LABEL, type Doc } from "@/api/documents";

/** 자료 공통 제목(12/29). 올릴 때 적은 제목 하나를 모든 화면이 같이 쓴다. 전에 올린 자료는 비어 있어 서버의 title(교직원=파일 이름, 학부모=종류·날짜)을 쓴다 */
export const MAX_DOC_TITLE = 60;
export const docTitle = (d: Pick<Doc, "title" | "display_title">) => d.display_title ?? d.title;

/** 제목 아래 작은 줄: '가정통신문 · 12/28'(서버 public_title과 같은 꼴). 제목이 이미 그 글이면 두 번 쓰지 않는다 */
export const docKind = (d: Pick<Doc, "title" | "display_title" | "doc_type" | "effective_from">) => {
  const line = `${DOC_TYPE_LABEL[d.doc_type] ?? "자료"} · ${Number(d.effective_from.slice(5, 7))}/${Number(d.effective_from.slice(8, 10))}`;
  return line === docTitle(d) ? null : line;
};

/** 고른 파일의 이름으로 제목 칸을 채운다(확장자 뺌). 맥 파일 이름은 자모가 풀려 있어 붙인다 */
export const titleFromFile = (name: string) => name.normalize("NFC").replace(/\.[a-z]+$/i, "").trim().slice(0, MAX_DOC_TITLE);
