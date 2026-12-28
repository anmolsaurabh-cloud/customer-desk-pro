FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir Pillow psycopg2-binary cryptography

COPY portal /app/portal

ENV PORT=8080
ENV PORTAL_DATA_DIR=/data
ENV PORTAL_SECURE_COOKIE=1
ENV PORTAL_SEED_DEMO=0
ENV PORTAL_ALLOW_PUBLIC_REGISTER=0

VOLUME ["/data"]
EXPOSE 8080

CMD ["python3", "-m", "portal.server"]
