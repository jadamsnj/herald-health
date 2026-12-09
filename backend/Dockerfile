# Herald Health API. One image for every clinic network; settings come from the environment.
FROM public.ecr.aws/docker/library/python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
RUN rm -rf tests companion .env* && useradd --uid 10001 --no-create-home herald && chown -R herald /app
USER herald
EXPOSE 8002
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8002/healthz', timeout=4).status == 200 else 1)"
# One worker: the 6:30/7:00/8:30 scheduler runs in-process. Scale with more tasks, and enable the
# scheduler (WINSLOW_SCHEDULER_ENABLED=true) on exactly one of them.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8002", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header"]
