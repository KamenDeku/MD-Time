FROM node:22-trixie-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim-trixie
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
# yt-dlp necesita Node para resolver YouTube.
COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY backend/requirements.txt /app/backend/
RUN pip install --no-cache-dir -r /app/backend/requirements.txt
COPY backend/app /app/backend/app
COPY --from=web /web/dist /app/frontend/dist
RUN mkdir /data && chown 1000:1000 /data
# Cookies guardadas desde Ajustes: el volumen vacío hereda este 1777 y la app crea dentro "privado" (0700)
# con su propio usuario, sea o no el 1000 (UID/GID en .env).
RUN mkdir /config && chmod 1777 /config
# Dentro del contenedor hay que escuchar en 0.0.0.0; compose.yaml lo publica solo en 127.0.0.1.
ENV MUSICA_DIR=/data MUSICA_HOST=0.0.0.0 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app/backend
USER 1000:1000
EXPOSE 8765
CMD ["python", "-m", "app"]
