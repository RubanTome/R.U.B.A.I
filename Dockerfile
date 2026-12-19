FROM python:3.15-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    RUBAI_HOST=0.0.0.0 \
    RUBAI_PORT=8000 \
    RUBAI_PROVIDER=anthropic

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY rubai ./rubai
COPY web ./web

# Don't run as root inside the container
RUN useradd --create-home rubai \
    && mkdir -p /home/rubai/.cache/huggingface \
    && chown -R rubai:rubai /home/rubai/.cache
USER rubai

EXPOSE 8000
CMD ["python", "-m", "rubai"]
