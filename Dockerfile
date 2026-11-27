FROM node:24-bookworm-slim AS frontend
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY vite.config.js ./
COPY frontend ./frontend
COPY examples ./examples
RUN npm run build

FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=2 MPLCONFIGDIR=/tmp/prakriya-mpl
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
    gosu libgl1 libegl1 libglib2.0-0 libgomp1 libportaudio2 tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 prakriya && useradd --uid 10001 --gid 10001 --no-create-home prakriya \
    && install -d -o 10001 -g 10001 /app/data /var/lib/prakriya
COPY prakriya ./prakriya
COPY stepsense ./stepsense
COPY configs ./configs
COPY models ./models
COPY --from=frontend /app/frontend/dist ./frontend/dist
COPY --chmod=755 scripts/start-production.sh /usr/local/bin/start-prakriya
COPY requirements-production.txt ./
RUN chmod -R a+rX prakriya stepsense configs models frontend && \
    pip install --no-cache-dir --only-binary=:all: -r requirements-production.txt && pip check
EXPOSE 8080
ENTRYPOINT ["/usr/local/bin/start-prakriya"]
