# Everything the system test does runs in this one container on the closed test network.
FROM python:3.12-slim-bookworm
RUN pip install --no-cache-dir docker==7.1.0 httpx[http2]==0.28.1 websockets==14.1 cryptography==44.0.0 pyyaml==6.0.2 psycopg[binary]==3.2.3
WORKDIR /st
COPY . /st
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["python", "-m", "st"]
