import type { FamilyClassPhoto } from "@/api/classPhotos";

/** 홈 '선생님이 사진을 올렸어요': 선생님이 공개한 반 사진 중 그날(YYYY-MM-DD), 고른 아이(없으면 반)의 이미지만.
    모두에게 보낸 사진은 각 아이의 child_ids에 들어 있고, child_ids가 없는 옛 응답은 반으로 거른다.
    반 피드 앨범은 보호자가 올린 사진이라 쓰지 않는다. 이 자료에는 올린 시각이 없다(찍은 날 taken_on만). */
export const teacherPhotosOn = (
  items: FamilyClassPhoto[] | undefined,
  classroomId: string | undefined,
  day: string,
  childId?: string,
) =>
  classroomId
    ? (items ?? []).filter(
        (p) =>
          p.taken_on === day &&
          p.media_type.startsWith("image/") &&
          (p.child_ids && childId ? p.child_ids.includes(childId) : p.classroom_id === classroomId),
      )
    : [];
