FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/home/adria
RUN apt-get update && apt-get install -y --no-install-recommends chromium chromium-sandbox tini libatomic1 \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --no-cache-dir 'aiohttp>=3.9,<4' 'playwright>=1.50,<2' \
    && groupadd --gid 10001 adria && useradd --uid 10001 --gid adria --create-home adria
WORKDIR /opt/adria
COPY preflight.py /opt/adria/preflight.py
USER 10001:10001
ENTRYPOINT ["/usr/bin/tini","--","/usr/local/bin/python","/opt/adria/preflight.py"]
