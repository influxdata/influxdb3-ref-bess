FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml /app/pyproject.toml
RUN pip install --no-cache-dir \
    "influxdb3-python>=0.8" \
    "httpx>=0.27" \
    "python-dotenv>=1.0" \
    "pydantic>=2.6"

COPY simulator /app/simulator

ENV PYTHONUNBUFFERED=1
CMD ["python", "-m", "simulator.main"]
