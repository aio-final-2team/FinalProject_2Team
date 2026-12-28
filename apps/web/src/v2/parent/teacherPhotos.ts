import type { FamilyClassPhoto } from "@/api/classPhotos";

/** 홈 '선생님이 사진을 올렸어요': 선생님이 공개한 반 사진 중 그날(YYYY-MM-DD), 고른 아이 반의 이미지만.
    반 피드 앨범은 보호자가 올린 사진이라 쓰지 않는다. 이 자료에는 올린 시각이 없다(찍은 날 taken_on만). */
export const teacherPhotosOn = (items: FamilyClassPhoto[] | undefined, classroomId: string | undefined, day: string) =>
  classroomId ? (items ?? []).filter((p) => p.taken_on === day && p.classroom_id === classroomId && p.media_type.startsWith("image/")) : [];
