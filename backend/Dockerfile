# 构建上下文为仓库根目录（需要同时打包 frontend/ 旧版 Demo 页面）：
#   docker build -f backend/Dockerfile -t ai-dance-companion .
#   docker run -p 8765:8765 --env-file backend/.env -v dance-data:/app/data -v dance-models:/root/.cache/rtmlib ai-dance-companion
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/app/data

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app/backend
COPY backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

COPY backend/ /app/backend/
COPY frontend/ /app/frontend/

# 业务数据与 RTMPose 权重缓存（首次识别时自动下载）挂载为卷
VOLUME ["/app/data", "/root/.cache/rtmlib"]
EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/v1/dance/health', timeout=4)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8765"]
