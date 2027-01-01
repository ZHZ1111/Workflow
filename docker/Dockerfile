ARG BASE=python:3.13-slim-bookworm
FROM ${BASE}
RUN python -m pip install --no-cache-dir --disable-pip-version-check pytest==9.1.1 coverage==7.16.1
COPY worker.py /opt/worker.py
USER 65534:65534
WORKDIR /tmp
ENTRYPOINT ["python", "-I", "-B", "/opt/worker.py"]
