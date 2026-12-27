FROM python:3.12-slim

WORKDIR /app

COPY portal /app/portal

ENV PORT=8080
ENV PORTAL_DATA_DIR=/data
ENV PORTAL_SECURE_COOKIE=1
ENV PORTAL_SEED_DEMO=0

VOLUME ["/data"]
EXPOSE 8080

CMD ["python3", "-m", "portal.server"]
