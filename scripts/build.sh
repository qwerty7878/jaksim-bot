#!/usr/bin/env bash
# Lambda 배포 패키지 만들기 (함수별로 build/<함수명>/ 에 생성).
# PyNaCl·Pillow는 네이티브 라이브러리라 맥에서 그냥 설치하면 Lambda(Linux)에서 실행되지 않는다.
# --platform 옵션으로 Linux용 휠을 받아 오므로 Docker 없이도 된다.
# boto3는 Lambda 런타임에 이미 있어서 넣지 않는다.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

build_function() {
  local name="$1"
  local src="$ROOT/functions/$name"
  local out="$ROOT/build/$name"

  rm -rf "$out"
  mkdir -p "$out"

  if [ -f "$src/requirements.txt" ]; then
    pip install \
      -r "$src/requirements.txt" \
      --platform manylinux2014_x86_64 \
      --platform manylinux_2_28_x86_64 \
      --implementation cp \
      --python-version 3.12 \
      --only-binary=:all: \
      --target "$out" \
      --quiet
  fi

  cp "$src"/*.py "$out"/
  cp -r "$ROOT/core" "$out/core"
  cp -r "$ROOT/channels" "$out/channels"
  cp -r "$ROOT/data" "$out/data"
  find "$out" -name "__pycache__" -type d -prune -exec rm -rf {} +
  echo "빌드 완료: $out"
}

build_function discord_handler
build_function scheduler_jobs
