import { useQuery } from "@tanstack/react-query";

/**
 * 사진 AI 정리 어댑터 (기획서 FR-15). 서버 사진 AI가 연결되기 전에는 팀이 만든 가상 사진(data/fixtures/virtual_photos,
 * 모두 AI로 만든 사진이고 실제 원아가 아니다)과 정답표(manifest.json)로 '정리 결과'를 만든다.
 * 서버 계약이 확정되면 이 파일의 공급부만 서버 응답으로 바꾼다.
 */
const ROOT = "https://raw.githubusercontent.com/aio-final-2team/FinalProject_2Team/develop/data/fixtures/virtual_photos/";

type Entry = { file: string; kind: string; children: { key: string; name: string }[]; faces: number | null; face_check?: Record<string, number> };

export type PhotoKind = "solo" | "small_group" | "group" | "class_wide" | "no_face" | "unknown" | "blurry";
export type AiPhoto = {
  id: string;
  url: string;
  kind: PhotoKind;
  /** 사진에 나온 우리 반 아이 */
  names: string[];
  /** 정리 결과: 알림장 후보로 남기는지 뺐는지, 뺀 이유 */
  keep: boolean;
  dropReason?: "blur" | "unknown";
  /** 대표 사진으로 쓸 수 있는지(한 아이가 두드러진 사진은 쓰지 않는다)와 못 쓰는 이유 */
  repOk: boolean;
  repWhy?: string;
  /** 아이 분류 유사도(%). 낮으면 선생님이 먼저 확인한다 */
  similarity?: number;
  check: boolean;
};

const CHECK_BELOW = 97;

/** 날짜로 고정된 순서: 같은 날에는 늘 같은 사진이 나온다 */
function seeded(seed: string) {
  let h = 2166136261;
  for (const c of seed) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
  return () => {
    h = Math.imul(h ^ (h >>> 15), 2246822507);
    h = Math.imul(h ^ (h >>> 13), 3266489909);
    h ^= h >>> 16;
    return (h >>> 0) / 4294967296;
  };
}

const pick = <T,>(list: T[], n: number, rnd: () => number) => {
  const a = [...list];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(rnd() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a.slice(0, n);
};

function toPhoto(e: Entry): AiPhoto {
  const kind: PhotoKind = e.kind === "unknown_kids" ? "unknown" : (e.kind as PhotoKind);
  const names = e.children.map((c) => c.name);
  const keep = kind !== "blurry" && kind !== "unknown";
  const dropReason = kind === "blurry" ? "blur" : kind === "unknown" ? "unknown" : undefined;
  const repOk = keep && kind !== "solo";
  const repWhy = kind === "solo" ? "한 아이가 두드러진 사진이에요" : undefined;
  const sims = e.face_check ? Object.values(e.face_check) : [];
  const similarity = sims.length ? Math.round(Math.min(...sims)) : undefined;
  return { id: e.file, url: ROOT + e.file, kind, names, keep, dropReason, repOk, repWhy, similarity, check: keep && similarity !== undefined && similarity < CHECK_BELOW };
}

/** 그날 선생님이 올린 사진 20장: 활동 장면 12(혼자 5·2~3명 4·4~6명 3)·반 전체 2·얼굴 없음 2·흐린 사진 3·명단 밖 아이 1 */
export function useAiPhotoBatch(date: string) {
  return useQuery({
    queryKey: ["virtual-photos", date],
    staleTime: 24 * 60 * 60_000,
    retry: 1,
    queryFn: async () => {
      const r = await fetch(ROOT + "manifest.json");
      if (!r.ok) throw new Error("가상 사진 정답표를 불러오지 못했어요");
      const all = ((await r.json()) as { photos: Entry[] }).photos;
      const rnd = seeded(date);
      const of = (k: string) => all.filter((p) => p.kind === k);
      const set = [...pick(of("solo"), 5, rnd), ...pick(of("small_group"), 4, rnd), ...pick(of("group"), 3, rnd), ...pick(of("class_wide"), 2, rnd), ...pick(of("no_face"), 2, rnd), ...pick(of("blurry"), 3, rnd), ...pick(of("unknown_kids"), 1, rnd)];
      return pick(set, set.length, rnd).map(toPhoto);
    },
  });
}
