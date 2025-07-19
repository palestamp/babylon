FROM python:3.12

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

RUN playwright install-deps
RUN playwright install chromium

COPY ./webapp .

EXPOSE 80

RUN mkdir -p /var/opt/babylon
VOLUME /var/opt/babylon

RUN python manage.py collectstatic --noinput

CMD ["sh", "-c", "python manage.py migrate && python manage.py runserver 0.0.0.0:80"]
