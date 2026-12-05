FROM python:3.11-slim
WORKDIR /app
COPY pyproject.toml LICENSE README.md ./
COPY src src
RUN pip install --no-cache-dir '.[platform]' && useradd --uid 10001 app
USER app
CMD ["uvicorn","sjn_platform.api:app","--host","0.0.0.0","--port","8010"]
