FROM python:3.13-alpine@sha256:2dafa4c95926379dcc636436837cce19e084c7c42cf65f141e011529febca06e AS base
FROM base AS dependencies
COPY cabinet_app/requirements-linux-amd64.lock /tmp/requirements.lock
RUN python -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir --require-hashes --only-binary=:all: -r /tmp/requirements.lock && /opt/venv/bin/pip uninstall -y pip
FROM base
WORKDIR /app
COPY --from=dependencies /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
RUN apk upgrade --no-cache && /usr/local/bin/python -m pip uninstall -y pip && rm -rf /usr/local/lib/python3.13/ensurepip && adduser -D -u 10001 demo
COPY whatsapp.py ./
COPY cabinet_app/*.py cabinet_app/
COPY cabinet_app/ai/ cabinet_app/ai/
COPY cabinet_app/config.example.json cabinet_app/
COPY cabinet_app/fixtures/*.pdf cabinet_app/fixtures/
COPY cabinet_app/clinic_ui/ cabinet_app/clinic_ui/
RUN install -d -m 700 -o demo /data
ENV CABINET_DATA_DIR=/data CABINET_UI_PORT=18791
USER demo
ENV PYTHONDONTWRITEBYTECODE=1
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=4s --start-period=15s --retries=6 CMD ["python", "-c", "import http.client as h; c=h.HTTPConnection('127.0.0.1',8080,timeout=3); c.request('GET','/webhook'); assert c.getresponse().status==403"]
CMD ["uvicorn","cabinet_app.webhook:app","--host","0.0.0.0","--port","8080","--no-access-log"]
