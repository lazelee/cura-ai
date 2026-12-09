# Hosted demo of the Cura nurse dashboard.
# Granite does not run in this container: it loads the recorded demo in data/demo/.
FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn

COPY cura ./cura
COPY data ./data

ENV CURA_AI_MODE=offline \
    CURA_DB_PATH=/tmp/cura/cura.db \
    CURA_DEMO_SNAPSHOT=data/demo/hosted_snapshot.db \
    PORT=7860

EXPOSE 7860
CMD gunicorn --workers 1 --threads 8 --bind 0.0.0.0:${PORT} "cura.web:create_app()"
