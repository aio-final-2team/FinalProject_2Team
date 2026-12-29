/** 서버가 받는 사진 한 장의 크기(5MiB) */
export const MAX_PHOTO_BYTES = 5 * 1024 * 1024;
/** 사진 올리기를 기다리는 시간. 큰 사진 20장은 100MB 가까이라 느린 폰 연결에서도 끝나게 3분을 준다 */
export const UPLOAD_MS = 180_000;
/** iOS 17까지의 사파리는 이보다 넓은 캔버스를 그리지 못한다 */
const MAX_PIXELS = 4096 * 4096;

/** 고른 사진 중 줄이지 못한 사진. message를 그대로 화면에 보여 준다 */
export class PhotoFileError extends Error {}

/** 큰 사진을 JPEG로 다시 저장한다. 방향은 브라우저가 세워서 그려 주므로 픽셀에 그대로 담긴다. 못 줄이면 null */
export async function shrink(file: File, { maxBytes = MAX_PHOTO_BYTES, maxEdge = Infinity, qualities = [0.9], shrinkMore = true } = {}): Promise<File | null> {
  const url = URL.createObjectURL(file);
  const img = new Image();
  const canvas = document.createElement("canvas");
  try {
    img.src = url;
    await img.decode();
    let scale = Math.min(1, maxEdge / Math.max(img.naturalWidth, img.naturalHeight), Math.sqrt(MAX_PIXELS / (img.naturalWidth * img.naturalHeight)));
    for (let i = 0; i < (shrinkMore ? 8 : qualities.length); i++) {
      canvas.width = Math.max(1, Math.floor(img.naturalWidth * scale));
      canvas.height = Math.max(1, Math.floor(img.naturalHeight * scale));
      const ctx = canvas.getContext("2d")!;
      ctx.fillStyle = "#fff"; /* JPEG는 투명을 못 담아 검게 나온다 */
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.imageSmoothingQuality = "high";
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", qualities[Math.min(i, qualities.length - 1)]));
      if (!blob) return null;
      if (blob.size <= maxBytes) return new File([blob], `${file.name.replace(/\.[^.]*$/, "")}.jpg`, { type: "image/jpeg", lastModified: file.lastModified });
      if (shrinkMore) scale *= Math.min(0.9, Math.sqrt(maxBytes / blob.size));
    }
    return null;
  } catch {
    return null;
  } finally {
    /* 폰은 캔버스 메모리를 늦게 돌려준다. 다음 사진 전에 비운다 */
    canvas.width = canvas.height = 0;
    URL.revokeObjectURL(url);
  }
}

/** 보내기 직전에 부른다. 5MB 이하는 원본 그대로, 넘는 사진만 줄인다. 폰 메모리 때문에 한 장씩 한다 */
export async function fitPhotos(files: File[]): Promise<File[]> {
  const out: File[] = [];
  for (const [i, file] of files.entries()) {
    const fit = file.size <= MAX_PHOTO_BYTES ? file : await shrink(file);
    if (!fit) throw new PhotoFileError(`${i + 1}번째 사진(${file.name})을 올릴 수 있는 크기로 줄이지 못했어요. 이 사진을 빼고 다시 올려 주세요.`);
    out.push(fit);
  }
  return out;
}
