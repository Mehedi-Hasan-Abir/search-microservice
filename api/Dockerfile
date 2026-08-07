# build stage
FROM python:3.11-slim AS build

RUN apt-get update && apt-get install -y --no-install-recommends protobuf-compiler && rm -rf /var/lib/apt/lists/*

WORKDIR /build

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY proto/search.proto proto/search.proto
RUN python -m grpc_tools.protoc -I proto --python_out=. --grpc_python_out=. proto/search.proto

# runtime stage
FROM python:3.11-slim AS runtime

RUN groupadd --gid 1000 appuser && useradd --uid 1000 --gid appuser --shell /usr/sbin/nologin appuser

WORKDIR /app

COPY --from=build /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=build /usr/local/bin /usr/local/bin
COPY --from=build /build/search_pb2.py /build/search_pb2_grpc.py /app/
COPY app/ /app/app/

RUN chown -R appuser:appuser /app
USER appuser

ENV PYTHONPATH=/app

EXPOSE 8000 50051

CMD ["sh", "-c", "python -m app.grpc_server & exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${UVICORN_WORKERS:-2}"]
