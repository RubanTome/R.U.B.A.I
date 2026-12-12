FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    RUBAI_HOST=0.0.0.0 \
    RUBAI_PORT=8000

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY rubai ./rubai
COPY web ./web

# Ne pas tourner en root dans le conteneur
RUN useradd --create-home rubai
USER rubai

EXPOSE 8000
CMD ["python", "-m", "rubai"]
