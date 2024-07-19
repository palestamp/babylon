

# Todo

## Page: Create a new Book
## Page: Edit existing Book
## Page: List Books
## Page: Create a PricePoint (needs better name)
## Page: Edit a PricePoint (needs better name)
## Page: Book info page with price trend
## Page: Library info page with price trend
## Functionality: automatically add book information based on ISBN
## Functionality: automatically update book PricePoint based on ISBN
## Page: Hygiene - detect missing information in the library, necessary update times and show them


# Scraping results

## Openlibrary

`https://openlibrary.org/search.json?isbn=9781785152245&fields=key,title,author_name,editions`

```json
{
    "numFound": 1,
    "start": 0,
    "numFoundExact": true,
    "docs": [
        {
            "author_name": [
                "Michel Houellebecq"
            ],
            "key": "/works/OL19793185W",
            "title": "S\u00e9rotonine",
            "editions": {
                "numFound": 2,
                "start": 0,
                "numFoundExact": true,
                "docs": [
                    {
                        "key": "/books/OL28731366M",
                        "title": "Serotonin",
                        "author_name": [
                            "Michel Houellebecq"
                        ]
                    }
                ]
            }
        }
    ],
    "num_found": 1,
    "q": "",
    "offset": null
}
```

`https://openlibrary.org/isbn/9781785152245.json`

```json
{
  "works": [
    {
      "key": "/works/OL19793185W"
    }
  ],
  "title": "Serotonin",
  "publishers": [
    "William Heinemann"
  ],
  "publish_date": "2019",
  "key": "/books/OL31914672M",
  "type": {
    "key": "/type/edition"
  },
  "identifiers": {

  },
  "isbn_13": [
    "9781785152245"
  ],
  "covers": [10658710],
  "lc_classifications": [
    ""
  ],
  "source_records": [
    "bwb:9781785152245"
  ],
  "latest_revision": 4,
  "revision": 4,
  "created": {
    "type": "/type/datetime",
    "value": "2021-02-02T19:46:59.191533"
  },
  "last_modified": {
    "type": "/type/datetime",
    "value": "2021-11-18T07:54:11.937973"
  }
}
```

`https://openlibrary.org/works/OL19793185W.json`

```json
{
  "title": "Sérotonine",
  "covers": [8597183, 9155576, 10122896, 10197057],
  "key": "/works/OL19793185W",
  "authors": [
    {
      "author": {
        "key": "/authors/OL300477A"
      },
      "type": {
        "key": "/type/author_role"
      }
    }
  ],
  "type": {
    "key": "/type/work"
  },
  "subjects": [
    "New York Times reviewed",
    "Fiction, general",
    "Romance literature",
    "Depressed persons",
    "Fiction",
    "Man-woman relationships",
    "Social conditions",
    "Agriculture",
    "Modern & contemporary fiction (post c 1945)"
  ],
  "links": [
    {
      "url": "https://www.nytimes.com/2019/11/18/books/review-serotonin-michel-houellebecq.html",
      "title": "New York Times review",
      "type": {
        "key": "/type/link"
      }
    }
  ],
  "latest_revision": 8,
  "revision": 8,
  "created": {
    "type": "/type/datetime",
    "value": "2019-06-14T21:23:26.140741"
  },
  "last_modified": {
    "type": "/type/datetime",
    "value": "2022-12-17T20:07:57.415940"
  }
}
```