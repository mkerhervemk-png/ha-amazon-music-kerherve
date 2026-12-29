FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/home/adria PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
RUN apt-get update && apt-get install -y --no-install-recommends tini libatomic1 \
    && python -m pip install --no-cache-dir 'aiohttp>=3.9,<4' 'playwright==1.66.1' \
    && python -m playwright install --with-deps --no-shell chromium \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 adria && useradd --uid 10001 --gid adria --create-home adria
WORKDIR /opt/adria
COPY preflight.py diagnostics.py /opt/adria/adria_amazon_music_connect/
USER 10001:10001
ENTRYPOINT ["/usr/bin/tini","--","/usr/local/bin/python","-m","adria_amazon_music_connect.preflight"]
