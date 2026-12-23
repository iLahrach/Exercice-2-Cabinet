FROM python:3.13-slim
WORKDIR /app
COPY cabinet_app/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && useradd -u 10001 demo
COPY whatsapp.py ./
COPY cabinet_app/*.py cabinet_app/
COPY cabinet_app/config.example.json cabinet_app/
COPY cabinet_app/fixtures/*.pdf cabinet_app/fixtures/
COPY cabinet_app/clinic_ui/ cabinet_app/clinic_ui/
RUN install -d -m 700 -o demo /data
ENV CABINET_DATA_DIR=/data CABINET_UI_PORT=18791
USER demo
ENV PYTHONDONTWRITEBYTECODE=1
EXPOSE 8080
CMD ["uvicorn","cabinet_app.webhook:app","--host","0.0.0.0","--port","8080","--no-access-log"]
