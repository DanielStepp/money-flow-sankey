# money-flow-sync: bank sync daemon (build from the repo root: docker build -f deploy/Dockerfile -t money-flow-sankey-sync:local .)
FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.14 /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY money_flow_sankey ./money_flow_sankey
RUN uv sync --frozen --no-dev && useradd -u 1000 -M app
ENV PATH=/app/.venv/bin:$PATH TZ=Europe/Berlin PYTHONUNBUFFERED=1
USER 1000
HEALTHCHECK --interval=5m --timeout=10s --start-period=2m \
  CMD python -c "import time,os,sys; sys.exit(0 if time.time()-os.path.getmtime('/data/heartbeat')<600 else 1)"
ENTRYPOINT ["money-flow-sankey", "daemon", "--data", "/data", "--secrets", "/secrets", "--site", "/site"]
