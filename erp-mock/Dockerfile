FROM python:3.13-slim-trixie
WORKDIR /srv
COPY requirements.txt .
RUN --mount=type=bind,target=/source \
    if [ -d /source/wheels ]; then \
      pip install --no-cache-dir --no-index --find-links=/source/wheels -r requirements.txt; \
    else pip install --no-cache-dir -r requirements.txt; fi
COPY app app
USER 10001
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--no-access-log"]
