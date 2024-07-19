rm -rf ./library/migrations
rm -rf db.sqlite3
python manage.py makemigrations library
python manage.py migrate