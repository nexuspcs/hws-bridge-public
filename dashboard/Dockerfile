FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY hwsdash ./hwsdash

# Not root. It writes to /data and nowhere else
RUN useradd --uid 1000 --create-home hws && mkdir /data && chown hws:hws /data
USER hws

EXPOSE 8095
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8095/healthz', timeout=4)"]

CMD ["uvicorn", "hwsdash.main:app", "--host", "0.0.0.0", "--port", "8095", "--proxy-headers", "--no-server-header"]
