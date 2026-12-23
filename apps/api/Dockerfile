FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

WORKDIR /app
COPY apps/api/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
# 자료 검색 임베딩(bge-m3)은 골라서 넣어요. GPU 묶음이 따라오지 않게 CPU용 torch를 먼저 깔아요.
ARG INSTALL_EMBEDDING=0
COPY apps/api/requirements-embedding.txt /tmp/requirements-embedding.txt
RUN if [ "$INSTALL_EMBEDDING" = "1" ]; then \
        pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu && \
        pip install --no-cache-dir -r /tmp/requirements-embedding.txt; \
    fi
# 얼굴 찾기는 기본으로 설치해요. 모델 파일도 빌드 때 받아 실행 중 내려받지 않아요.
ARG INSTALL_PHOTO_AI=1
ENV PHOTO_MODEL_DIR=/opt/insightface
COPY apps/api/requirements-photo.txt /tmp/requirements-photo.txt
RUN if [ "$INSTALL_PHOTO_AI" = "1" ]; then \
        apt-get update && apt-get install -y --no-install-recommends g++ && \
        pip install --no-cache-dir -r /tmp/requirements-photo.txt && \
        python -c 'from hashlib import sha256; from io import BytesIO; from pathlib import Path; import sys; from urllib.request import urlopen; from zipfile import ZipFile; root=Path("/opt/insightface/models/buffalo_l"); root.mkdir(parents=True); archive=ZipFile(BytesIO(urlopen("https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip", timeout=300).read())); hashes={"det_10g.onnx":"5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91", "w600k_r50.onnx":"4c06341c33c2ca1f86781dab0e829f88ad5b64be9fba56e56bc9ebdefc619e43"}; models={name:archive.read(name) for name in hashes}; all(sha256(data).hexdigest() == hashes[name] for name,data in models.items()) or sys.exit("얼굴 모델 SHA-256이 달라요."); [(root / name).write_bytes(data) for name,data in models.items()]' && \
        apt-get purge -y --auto-remove g++ && rm -rf /var/lib/apt/lists/*; \
    fi
# GPU 서버용 이미지에만 넣어요(infra/gpu-worker). CPU판과 같은 폴더를 쓰니 먼저 지우고 바꿔요.
ARG PHOTO_GPU=0
RUN if [ "$PHOTO_GPU" = "1" ]; then \
        pip uninstall -y onnxruntime && pip install --no-cache-dir "onnxruntime-gpu[cuda,cudnn]==1.32.0"; \
    fi
COPY apps/api/app ./app
COPY agents ./agents
COPY tools/public_apis ./tools/public_apis
COPY tools/mcp ./tools/mcp
COPY data/external ./data/external
COPY apps/api/alembic.ini ./apps/api/alembic.ini
COPY apps/api/migrations ./apps/api/migrations
COPY db/seeds ./db/seeds
COPY data/fixtures/kg-demo-01 ./data/fixtures/kg-demo-01
COPY data/fixtures/org_directory ./data/fixtures/org_directory
COPY data/fixtures/virtual_photos/face_embeddings.json ./data/fixtures/virtual_photos/face_embeddings.json
# 기동 시드(db.seeds.photos·mock)가 가상 원아 얼굴 기준(seed_gallery)을 만들 때 읽어요. 빠지면 API가 뜨지 않아요.
COPY data/fixtures/virtual_photos/manifest.json ./data/fixtures/virtual_photos/manifest.json
COPY data/fixtures/virtual_photos/faces ./data/fixtures/virtual_photos/faces
# 지난 2주 가상 자료 시드(db.seeds.history)가 반 사진·소식 사진으로 써요. 모두 AI로 만든 가상 사진이에요.
COPY data/fixtures/virtual_photos/scenes ./data/fixtures/virtual_photos/scenes
COPY data/fixtures/virtual_photos/blurry ./data/fixtures/virtual_photos/blurry
# 햇님반 기준 얼굴과 지난 2주 사진은 목록과 함께 한 폴더에 있어요.
COPY data/fixtures/virtual_photos/sun ./data/fixtures/virtual_photos/sun
COPY apps/api/entrypoint.sh ./apps/api/entrypoint.sh

EXPOSE 8000
ENTRYPOINT ["bash", "/app/apps/api/entrypoint.sh"]
# 앞단(Caddy)은 논 연결을 2분 들고 있다가 다시 써요. API가 먼저 끊으면 그 순간의 요청이 실패해서 더 오래 들고 있어요.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-keep-alive", "130"]
