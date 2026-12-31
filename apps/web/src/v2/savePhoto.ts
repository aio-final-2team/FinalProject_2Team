import { Capacitor, registerPlugin } from "@capacitor/core";

/** 폰 사진첩에 사진을 넣는 앱 껍데기 플러그인(android/…/SavePhotoPlugin.java). 앱 안에서는 브라우저의 내려받기가 되지 않는다 */
const SavePhoto = registerPlugin<{ save(options: { data: string; name: string; mime: string }): Promise<void> }>("SavePhoto");

const base64 = (blob: Blob) => new Promise<string>((done, fail) => {
  const reader = new FileReader();
  reader.onload = () => done(String(reader.result).split(",", 2)[1] ?? "");
  reader.onerror = () => fail(reader.error);
  reader.readAsDataURL(blob);
});

/** 크게 보던 사진을 저장한다. 앱은 끝나도 폰이 알려 주지 않아서 화면이 말해야 한다(true). 브라우저는 스스로 보여 준다(false) */
export async function savePhoto(url: string, name: string): Promise<boolean> {
  const blob = await fetch(url).then((r) => r.blob());
  const mime = blob.type || "image/jpeg";
  const file = `${name}.${mime === "image/png" ? "png" : mime === "image/webp" ? "webp" : "jpg"}`;
  if (Capacitor.isNativePlatform()) {
    await SavePhoto.save({ data: await base64(blob), name: file, mime });
    return true;
  }
  /* 폰 브라우저는 공유 창의 '이미지 저장'이 사진첩에 바로 들어간다. 컴퓨터는 파일로 받는다 */
  const shared = new File([blob], file, { type: mime });
  if (matchMedia("(pointer: coarse)").matches && navigator.canShare?.({ files: [shared] })) {
    await navigator.share({ files: [shared] });
    return false;
  }
  const a = document.createElement("a");
  a.href = url;
  a.download = file;
  a.click();
  return false;
}
