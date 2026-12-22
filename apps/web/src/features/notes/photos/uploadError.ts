import { ApiError } from "@/api/client";
import { PhotoFileError } from "@/lib/photoFile";

export function uploadError(error: unknown): string {
  if (error instanceof PhotoFileError) return error.message;
  if (!(error instanceof ApiError)) return "사진을 올리지 못했어요. 다시 시도해 주세요.";
  const details = error.details as { filename?: unknown; problem?: unknown } | undefined;
  if (typeof details?.filename === "string" && typeof details.problem === "string") {
    return `${details.filename}: ${details.problem} 이번에 고른 사진은 아직 올라가지 않았어요. 이 파일을 빼고 다시 올려 주세요.`;
  }
  return error.message;
}
