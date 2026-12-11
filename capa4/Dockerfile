# Capa 4 · imagen CPU por defecto. Para GPU: FROM nvidia/cuda:11.8.0-cudnn8-runtime-ubuntu22.04 + pip de torch cu118.
FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 git build-essential && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu && pip install --no-cache-dir -r requirements.txt
COPY capa4 ./capa4
COPY config.yaml .
ENV CAPA4_MODELOS=/app/modelos CAPA4_CONFIG=/app/config.yaml CAPA4_DEVICE=cpu
VOLUME ["/app/modelos"]
EXPOSE 8000
CMD ["uvicorn", "capa4.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
