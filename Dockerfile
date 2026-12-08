FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY stylebot ./stylebot

# Mounted at runtime: .env and bots/ (secrets, read-only), data/ (archives + state)
RUN useradd --uid 10001 --no-create-home bot && mkdir -p data && chown bot data
USER bot

EXPOSE 8787
HEALTHCHECK --interval=60s --timeout=5s --start-period=60s \
  CMD python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8787/healthz', timeout=4)" || exit 1
CMD ["python", "-m", "stylebot", "serve", "--port", "8787"]
