FROM python:3.13-slim
WORKDIR /app
COPY cabinet_app/requirements.txt ./
COPY cloud/requirements.txt cloud/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt -r cloud/requirements.txt && useradd -u 10001 demo
COPY whatsapp.py ./
COPY cabinet_app/*.py cabinet_app/
COPY cabinet_app/ai/ cabinet_app/ai/
COPY cabinet_app/clinic_ui/ cabinet_app/clinic_ui/
COPY cloud/*.py cloud/*.sql cloud/
USER demo
ENV PYTHONDONTWRITEBYTECODE=1
CMD ["uvicorn", "cloud.api:webhook", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]
