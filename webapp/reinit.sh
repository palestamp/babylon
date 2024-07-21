rm -rf ./library/migrations
rm -rf db.sqlite3
python manage.py makemigrations library
python manage.py migrate
DJANGO_SUPERUSER_PASSWORD=admin python manage.py createsuperuser --no-input --email admin@gmail.com --username admin