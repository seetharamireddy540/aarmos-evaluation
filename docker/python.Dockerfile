# One image for the three Python components; each compose service picks its own folder and command.
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY order-service/main.py order-service/main.py
COPY mcp_server/server.py mcp_server/server.py
COPY agent/main.py agent/main.py
COPY demo/check.py demo/check.py
RUN useradd --uid 10002 --no-create-home app
USER app
