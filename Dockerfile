FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt fastapi uvicorn

COPY . .
RUN mkdir -p /app/runs && chmod -R 777 /app/runs

EXPOSE 8000

CMD ["uvicorn", "app_cloud:app", "--host", "0.0.0.0", "--port", "8000"]
