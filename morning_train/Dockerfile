FROM python:3.12-alpine
RUN apk add --no-cache tzdata
WORKDIR /app
COPY *.py /app/
COPY web /app/web
CMD ["python", "-u", "/app/app.py"]
