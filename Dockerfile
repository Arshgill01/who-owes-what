# Production container for Who Owes What (Surat Trade-Association Case Desk)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WHO_OWES_WHAT_DEMO_MODE=1 \
    HOST=0.0.0.0 \
    PORT=8000

WORKDIR /app

# Install poppler-utils (pdftoppm for PDF invoice OCR) and uv
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir uv

COPY pyproject.toml uv.lock README.md ./
COPY src/ ./src/
COPY data/ ./data/

RUN uv sync --frozen --no-dev

# Drop privileges
RUN useradd --create-home --uid 10001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1

CMD ["uv", "run", "--no-sync", "python", "-m", "who_owes_what.web.server", "--host", "0.0.0.0", "--port", "8000", "--demo"]
