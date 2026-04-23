FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir \
    "fastapi>=0.110" "uvicorn[standard]>=0.29" "jinja2>=3.1" "httpx>=0.27"

COPY ui /app/ui

ENV PYTHONUNBUFFERED=1
CMD ["uvicorn", "ui.app:app", "--host", "0.0.0.0", "--port", "8080"]
