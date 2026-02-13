FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY app.py ./app.py

RUN pip install --no-cache-dir "fastmcp>=2.14.5,<4"

ENV CALLS_DB_PATH=/app/calls.db \
    MCP_TRANSPORT=stdio \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=8000

EXPOSE 8000

CMD ["python", "app.py"]
