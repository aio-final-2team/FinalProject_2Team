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
# 얼굴 찾기는 선택 설치예요. 모델 파일도 빌드 때 받아 실행 중 내려받지 않아요.
ARG INSTALL_PHOTO_AI=0
ENV PHOTO_MODEL_DIR=/opt/insightface
COPY apps/api/requirements-photo.txt /tmp/requirements-photo.txt
RUN if [ "$INSTALL_PHOTO_AI" = "1" ]; then \
        apt-get update && apt-get install -y --no-install-recommends g++ && \
        pip install --no-cache-dir -r /tmp/requirements-photo.txt && \
        python -c 'from io import BytesIO; from pathlib import Path; from urllib.request import urlopen; from zipfile import ZipFile; root=Path("/opt/insightface/models/buffalo_l"); root.mkdir(parents=True); archive=ZipFile(BytesIO(urlopen("https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip", timeout=300).read())); [(root / name).write_bytes(archive.read(name)) for name in ("det_10g.onnx", "w600k_r50.onnx")]' && \
        apt-get purge -y --auto-remove g++ && rm -rf /var/lib/apt/lists/*; \
    fi
COPY apps/api/app ./app
COPY agents ./agents
COPY tools/public_apis ./tools/public_apis
COPY data/external ./data/external
COPY apps/api/alembic.ini ./apps/api/alembic.ini
COPY apps/api/migrations ./apps/api/migrations
COPY db/seeds ./db/seeds
COPY data/fixtures/kg-demo-01 ./data/fixtures/kg-demo-01
COPY data/fixtures/virtual_photos/face_embeddings.json ./data/fixtures/virtual_photos/face_embeddings.json
COPY apps/api/entrypoint.sh ./apps/api/entrypoint.sh

EXPOSE 8000
ENTRYPOINT ["bash", "/app/apps/api/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
