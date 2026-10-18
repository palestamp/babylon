

# Todo

## Library

* Page: lists of books (which acts as tags)
* AUX: make logging functionality clean in scraping modules
* AUX: organise complex queries
* AUX: fix re-saving images every time book is updated.
* AUX: integrate https://docs.astral.sh/ruff/ linter
* AUX: update https://blog.pecar.me/sqlite-django-config after Django 5.1
* AUX: use maintainable version of bootstrap

## Portfolio tracking

# API

Read-only GraphQL API at `POST /library/api/graphql/` (GraphiQL in dev mode). Authenticate with a token
(`DJANGO_DEVELOPMENT=1 uv run python manage.py generate_api_token <user>`) or a logged-in session.

```bash
curl -H "Authorization: Token $TOKEN" -H "Content-Type: application/json" \
  -d '{"query": "{ books(owned: true, limit: 5) { title author averageRating reviews { rating dateRead } lists { slug } } }"}' \
  http://127.0.0.1:8000/library/api/graphql/
```

More queries:

```graphql
{ books(search: "#own @fiction") { id title isOwned isSold isRead } }
{ book(id: 1) { title works { title numberOfPages } recommendations { similarityScore recommendedBook { title } } } }
{ lists { name slug } }
{ list(slug: "favourites") { name books { title } } }
{ reviews(bookId: 1) { rating review dateRead } }
```

# Useful commands

