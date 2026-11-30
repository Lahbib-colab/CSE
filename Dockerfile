FROM python:3.12-slim
WORKDIR /app
COPY server.py ./
COPY static ./static
ENV CSE_DB=/data/cse.sqlite3 CSE_HOST=0.0.0.0 CSE_PORT=8080
RUN useradd -r -u 10001 cse && mkdir /data && chown cse /data
USER cse
VOLUME /data
EXPOSE 8080
CMD ["python3", "server.py"]
