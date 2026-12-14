FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 SMARTMAIL_DATA=/data
WORKDIR /src
RUN pip install --no-cache-dir "fastapi>=0.115" "uvicorn[standard]>=0.30" "pydantic>=2.7" \
      "httpx>=0.27" "python-multipart>=0.0.9" "mcp<2" "pytest>=8"
COPY pyproject.toml README.md LICENSE ./
COPY smartmail ./smartmail
COPY tests ./tests
RUN pip install --no-cache-dir --no-deps . \
 && useradd --uid 1000 --create-home smartmail \
 && mkdir -p /data && chown smartmail /data
USER smartmail
EXPOSE 8770
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s \
  CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/api/v1/health' % os.environ.get('SMARTMAIL_PORT','8770'))"
CMD ["smartmail", "serve"]
