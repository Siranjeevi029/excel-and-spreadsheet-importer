FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY agent/ ./agent/
COPY .env.example .

# Excel COM automation requires real Windows + Office and cannot run in this
# (Linux) container. EXCEL_BACKEND defaults to the headless openpyxl writer
# here; override at `docker run` time if you have a Windows container host
# with Office installed and want EXCEL_BACKEND=com instead.
ENV EXCEL_BACKEND=openpyxl \
    EXCEL_VISIBLE=false \
    OUTPUT_DIR=/data/output \
    TRACE_DIR=/data/traces \
    MEMORY_PATH=/data/memory/history.json

VOLUME ["/data", "/app/secrets"]

ENTRYPOINT ["python", "-m", "agent"]
CMD ["--help"]
