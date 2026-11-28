/**
 * 알림장 사진 정리 시연용 자료 (기획서 FR-15). 서버에 알림장 사진 칸과 사진 AI가 아직 없어서,
 * 가상 아이 사진(data/fixtures/virtual_photos, 모두 AI로 만든 사진)에서 고른 11장과 고정된 정리 결과를 쓴다.
 * 서버 형식이 정해지면 이 파일만 서버 응답으로 바꾼다. 실제 원아 사진은 쓰지 않는다.
 */
export type MockKid = { id: string; name: string };
export type MockPhoto = {
  id: string;
  src: string;
  /** 정답표의 사진 종류: 반 전체, 여러 명, 두세 명, 한 명, 아이 없음 */
  kind: "wide" | "group" | "small" | "solo" | "noface";
  /** 흐린 사진이면 흐림 종류. 정리할 때 자동으로 뺀다 */
  blur?: "defocus" | "shake";
  kids: MockKid[];
};

const kid = (suffix: string, name: string): MockKid => ({ id: `00000000-0000-4000-8000-00000000${suffix}`, name });
const K = {
  gaon: kid("5401", "가온"),
  naerae: kid("5402", "나래"),
  daon: kid("5403", "다온"),
  yeoreum: kid("5409", "여름"),
  yunseul: kid("5410", "윤슬"),
  eden: kid("5411", "이든"),
  jian: kid("5413", "지안"),
  haram: kid("5415", "하람"),
  hangyeol: kid("5416", "한결"),
  roa: kid("5418", "로아"),
  ara: kid("5408", "아라"),
  haneul: kid("0501", "하늘"),
  noeul: kid("0503", "노을"),
};

const p = (id: string, kind: MockPhoto["kind"], kids: MockKid[], blur?: MockPhoto["blur"]): MockPhoto => ({ id, src: `/mock-photos/${id}.jpg`, kind, kids, blur });

export const MOCK_PHOTOS: MockPhoto[] = [
  p("wide-1", "wide", []),
  p("group-1", "group", [K.jian, K.daon, K.haneul, K.hangyeol, K.naerae]),
  p("group-2", "group", [K.gaon, K.eden, K.noeul, K.yeoreum]),
  p("small-1", "small", [K.eden, K.roa]),
  p("small-2", "small", [K.haram, K.ara, K.naerae]),
  p("small-3", "small", [K.haneul, K.yunseul, K.yeoreum]),
  p("solo-1", "solo", [K.gaon]),
  p("solo-2", "solo", [K.naerae]),
  p("blur-1", "solo", [K.haneul], "defocus"),
  p("blur-2", "solo", [K.yunseul], "shake"),
  p("noface-1", "noface", []),
];

/** 대표 사진으로 쓸 수 있는지. 특정 아이가 두드러지지 않는 사진(반 전체, 3명 이상, 아이가 안 나온 사진)만 된다. 안 되면 이유를 돌려준다 */
export function repBlock(ph: MockPhoto, excluded: boolean): string | null {
  if (excluded) return "뺀 사진이에요";
  if (ph.kids.length === 1) return "한 아이가 크게 나왔어요";
  if (ph.kids.length === 2) return "두 아이만 나왔어요";
  return null;
}
