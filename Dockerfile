FROM python:3.12-slim

WORKDIR /app

# Install uv
RUN pip install --no-cache-dir uv

# Copy project metadata
COPY pyproject.toml uv.lock ./

# Install dependencies (creates .venv)
RUN uv sync --frozen --no-dev

# Ensure venv is used
ENV PATH="/app/.venv/bin:$PATH"

# Copy application code
COPY call_logger_server.py index.html ./

EXPOSE 8000

CMD ["python", "call_logger_server.py"]
