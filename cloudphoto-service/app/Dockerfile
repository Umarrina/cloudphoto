FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY --chmod=0444 storage.py api.py download.py ./
ENV PORT=8080 PYTHONUNBUFFERED=1
EXPOSE 8080
USER 10001
CMD ["sh", "-c", "exec gunicorn --no-control-socket --bind 0.0.0.0:$PORT --timeout 60 --workers 1 --threads 2 'api:create_app()'"]
