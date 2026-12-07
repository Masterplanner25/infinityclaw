# Infinity Claw on the server, as the runtime's tool-path consumer (runtime IDEM-13 soak).
# Build context: ~/claw (the infinityclaw checkout). Nothing here is part of the app's stack.
# gcc + libpq-dev: aindy-runtime pins psycopg2, which has no Linux wheels.
FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends curl gcc libc6-dev libpq-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY . /app
# setuptools upgraded first: python:3.11-slim bundles 79.0.1 (GHSA-h35f-9h28-mq5c,
# GHSA-xmj3-9gf7-h52w). Nothing in Claw requires it; see infinityclaw docs/CI.md.
RUN pip install --no-cache-dir --upgrade pip setuptools
RUN pip install --no-cache-dir ".[aindy,telegram]" "pytest>=8" "pytest-asyncio>=0.23"
ENV HOME=/state PYTHONUNBUFFERED=1
CMD ["python", "-m", "claw", "--config", "/deploy/claw.server.toml", "start"]
