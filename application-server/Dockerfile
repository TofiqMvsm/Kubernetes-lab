FROM registry.hpc.ut.ee/mirror/library/python:3.11-slim
WORKDIR /app
ENV PROMETHEUS_DISABLE_CREATED_SERIES=True
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py .
EXPOSE 8080
CMD ["python", "app.py"]
