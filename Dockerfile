FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DJANGO_DEBUG=0 MODEL_DIR=/artifacts
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --no-create-home app && mkdir /artifacts && chown app /artifacts
USER app
EXPOSE 8000
# The timeout applies to web requests only: other commands override CMD.
CMD ["env", "POSTGRES_STATEMENT_TIMEOUT_MS=10000", "gunicorn", "config.wsgi", "--bind=0.0.0.0:8000", "--workers=2", "--threads=4", \
     "--worker-tmp-dir=/dev/shm", "--access-logfile=-"]
