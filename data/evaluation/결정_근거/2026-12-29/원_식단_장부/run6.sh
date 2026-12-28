#!/bin/bash
# run6.sh <small|eye|big> <새 판> — 앱 코드가 있는 최상위에서 실행한다. 묶음을 JOBS개씩 나란히 돌리고 끝나면 바로 채점한다.
# ROOT = 이 폴더를 붙인 곳. 결과는 $ROOT/run6_out/<단계> 에 쓴다. 이미 있는 파일은 덮어쓰지 않고 멈춘다(다시 잴 땐 OUT을 바꾼다).
# big의 옛 판은 3차(run3_out)와 5차(run5_out/r5_old.json) 결과를 다시 쓴다.
set -u
export STEP=$1 NEW=$2 ROOT=${ROOT:-/probe} PY=${PY:-python}
export OUT=${OUT:-$ROOT/run6_out}/$STEP
mkdir -p "$OUT"
one() { # <묶음 폴더> <출력 이름> <회> [문항…] 또는 weeks|links <출력 이름> <회> [k/n]
  local kind=$1 out=$OUT/$2 rounds=$3; shift 3
  if [ "$kind" = weeks ] || [ "$kind" = links ]; then $PY "$ROOT/weeks6.py" "$kind" "$out.jsonl" "$rounds" "$@"
  else $PY "$ROOT/probe.py" --set "$ROOT/$kind" --old "$ROOT/$kind/old" --new-ref "$NEW" --out "$out.json" --rounds "$rounds" --only new ${1:+--ids "$@"}; fi > "$out.log" 2>&1 || { echo "멈춤 $out"; return 1; }
}
export -f one
pick() { awk -v k="$2" -v n="$3" 'NF && ++i % n == k % n' <<< "$1" | tr '\n' ' '; }
jobs() {
  case $STEP in
    small) for q in 01 03 04 08; do echo "r5 r5-$q ${ROUNDS:-10} r5-$q"; done; echo "links links ${ROUNDS:-10}" ;;
    eye) for k in 1 2 3 4 5 6 7 8 9; do echo "weeks weeks$k ${ROUNDS:-3} $k/9"; done ;;
    big) local main r5; main=$($PY -c 'import json,sys; print(*[c["id"] for c in json.load(open(sys.argv[1])) if c["type"] == "allergy"], sep="\n")' "$ROOT/cases.json"); r5=$(printf 'r5-%02d\n' $(seq 20))
      for k in $(seq 10); do echo "weeks weeks$k ${ROUNDS:-10} $k/10"; echo ". main$k ${ROUNDS:-10} $(pick "$main" $k 10)"; done
      for k in 1 2; do echo "r5 r5$k ${ROUNDS:-10} $(pick "$r5" $k 2)"; done
      echo "recheck3 recheck3 ${ROUNDS:-10}"; echo "legend3 legend3 ${ROUNDS:-10}" ;;
    *) echo "모르는 단계 $STEP" >&2 ;;
  esac
}
jobs | xargs -P "${JOBS:-9}" -I{} bash -c 'one {}'; R=$?
$PY "$ROOT/tally6.py" "$STEP" "$OUT" > "$OUT/result.md" && cat "$OUT/result.md" || R=1
exit $R
