FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    DATA_DIR=/app/data HOME=/home/converter
RUN apt-get update && apt-get install -y --no-install-recommends \
    libreoffice-writer fonts-liberation2 fonts-dejavu-core fonts-crosextra-carlito \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 converter \
    && install -d -o converter -g converter /app/data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chown=converter:converter app/ ./app/
COPY --chown=converter:converter examples/ ./examples/
USER converter
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:3000/api/health', timeout=3)"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "3000", "--no-access-log"]
