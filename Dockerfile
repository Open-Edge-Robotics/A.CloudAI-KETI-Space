# syntax=docker/dockerfile:1
FROM node:24-bookworm-slim AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright \
    SHOECARE_CHROME=/usr/local/bin/container-chromium
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && python -m playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app \
    && mkdir -p /app/data /app/chrome_cdp_profile \
    && touch /app/chrome.log \
    && chown -R app:app /app
COPY --chmod=755 deploy/container-chromium /usr/local/bin/container-chromium
COPY backend/ ./backend/
COPY scripts/run_server.py ./scripts/run_server.py
COPY resources/models/ ./resources/models/
COPY --from=frontend /build/dist/ ./frontend/dist/
USER app
EXPOSE 8000
CMD ["python", "scripts/run_server.py"]
