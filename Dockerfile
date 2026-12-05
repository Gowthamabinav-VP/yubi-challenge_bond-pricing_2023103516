FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update && \
    apt-get install -y --no-install-recommends make && \
    rm -rf /var/lib/apt/lists/*

COPY pyproject.toml .
RUN pip install --upgrade pip==24.3.1 && \
    pip install .[dev]

COPY src/ ./src/
COPY tests/ ./tests/
COPY Makefile README.md SUBMISSION.md ./

RUN mkdir -p /app/sample_data /app/output

CMD ["make", "run"]
