#!/usr/bin/env bash
# 시험 페이지가 쓰는 얼굴 도구(MediaPipe Tasks Vision 1.4.0)와 모델을 받아요. 큰 파일이라 저장소에는 안 넣어요.
set -euo pipefail
cd "$(dirname "$0")"
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
(cd "$tmp" && npm pack @mediapipe/tasks-vision@1.4.0 --silent >/dev/null && tar xzf mediapipe-tasks-vision-1.4.0.tgz)
mkdir -p vendor/wasm models
cp "$tmp/package/vision_bundle.mjs" vendor/
cp "$tmp/package/wasm/vision_wasm_internal."* vendor/wasm/
curl -sfL -o models/face_landmarker.task \
  https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task
echo "준비 끝: vendor/ models/"
