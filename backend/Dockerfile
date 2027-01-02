# GRAM City backend (FastAPI)
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends build-essential curl \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8001
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD curl -fsS http://localhost:8001/api/ || exit 1
# the site in as many processes as the computer can carry (WORKERS=3 sets the number); the background jobs — payments,
# production, mailings — live in the separate `jobs` service of docker-compose.yml
CMD ["python", "run_site.py", "--host", "0.0.0.0", "--port", "8001"]
