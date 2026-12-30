const plain = (c: string) => /[0-9A-Za-z]/.test(c);

/** 값이 글에 글자 그대로 있는지(띄어쓰기 차이만 허용). 서버 care_read.py `_quoted`와 같은 판정이다.
 *  숫자나 단위를 자른 값은 다른 값이다: "2.5ml"의 "5ml"·"2.5"·"2.5m"은 없는 것으로 본다. 잘렸는지는 띄어쓰기가 있는 원문에서 본다.
 *  둘 중 하나를 바꾸면 같이 바꾼다. 같은 표(apps/web/tests/quoted-cases.json)를 두 쪽 시험이 읽는다 */
export function quoted(raw: string, body: string): boolean {
  const value = raw.replace(/\s+/g, "");
  if (!value) return false;
  const places = [...body.matchAll(/\S/g)].map((m) => m.index);
  const source = places.map((i) => body[i]).join("");
  const tail = value[value.length - 1];
  for (let at = source.indexOf(value); at >= 0; at = source.indexOf(value, at + 1)) {
    const before = body.slice(0, places[at]), after = body.slice(places[at + value.length - 1] + 1);
    /* 부호·분수·범위를 자르거나 이음표인지 모르면 비워 다시 묻는다. 띄어 써도 앞이 숫자면("2. 5ml") 한 값일 수 있다 */
    const cutFront = plain(value[0]) && /[0-9A-Za-z][.,]?$|[0-9][.,]?\s+$|[+\-−±/⁄／–—]\s*$|[.,]$/.test(before);
    /* 숫자로 끝난 값 뒤의 글자("2.5 ml")는 뗀 단위일 수 있다. "12:30에"처럼 시:분은 그 자체로 끝난 값이다 */
    const unit = /\p{Nd}/u.test(tail) && !/(^|\P{Nd})\p{Nd}{1,2}:\p{Nd}{2}$/u.test(value) && /^\s*[\p{L}\p{N}]/u.test(after);
    if (!cutFront && !unit && !(plain(tail) && /^[.,]?[0-9A-Za-z]|^[+\-−±/⁄／–—]\s*[0-9]/.test(after))) return true;
  }
  return false;
}
