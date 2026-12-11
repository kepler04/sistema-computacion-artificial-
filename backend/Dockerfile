# Capas 1-3 y 5 · API del sistema + worker de la cola hacia la Capa 4
FROM python:3.12-slim
WORKDIR /app
# OpenCV (lo usa el OCR) necesita estas librerías del sistema en la imagen slim
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
ENV ALMACEN_DIR=/datos/almacen
VOLUME ["/datos"]
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]
