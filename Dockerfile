FROM python:3.12-slim

# ffmpeg for rendering, fonts for subtitles/thumbnails
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core fontconfig \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY recap ./recap
COPY assets ./assets

ENV RECAP_CONFIG=/app/config.yaml PYTHONUNBUFFERED=1
EXPOSE 8000
CMD ["uvicorn", "recap.server:app", "--host", "0.0.0.0", "--port", "8000"]
