

# Todo

* Page: Adding/Editing PriceUpdates
* Page: Library info page with price trend
* BookList: search functionality
* Model: add read dates
* AUX: make logging functionality clean in scraping modules
* AUX: retry price updates and scraping on failure
* AUX: organise complex queries
* AUX: integrate https://docs.astral.sh/ruff/ linter
* AUX: update to Django 5.1
* AUX: update https://blog.pecar.me/sqlite-django-config after Django 5.1
* AUX: add parsing details from goodreads

# Useful commands

* Dump data: `python manage.py dumpdata library`
docker run -d -p 3000:8080 -e OPENAI_API_KEY=E7QNTRAgk37wFSJ0wsPGT3BlbkFJu2SuPcN3HF3BCbPtpLnN -v open-webui:/app/backend/data --name open-webui --restart always ghcr.io/open-webui/open-webui:main