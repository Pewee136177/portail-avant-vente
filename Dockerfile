FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home app
COPY manage.py ./
COPY portail ./portail
COPY atelier ./atelier
RUN AV_SECRET_KEY=build-stage-only-no-user-secret-used-for-static-assets AV_DATABASE=sqlite python manage.py collectstatic --noinput
USER 10001
EXPOSE 8000
CMD ["gunicorn","--bind","0.0.0.0:8000","--workers","2","--threads","2","--timeout","60","--access-logfile","-","portail.wsgi:application"]
