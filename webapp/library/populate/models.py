import dataclasses
import typing as t
from dataclasses import dataclass


@dataclass
class BookInfo:
    isbn: str | None = None
    title: str | None = None
    description: str | None = None
    author: str | None = None
    publisher: str | None = None
    publish_year: int | None = None
    first_publish_year: int | None = None
    language_code: str | None = None
    number_of_pages: int | None = None
    goodreads_id: str | None = None
    image_link: str | None = None

    def merge_fields_if_none(self, other: t.Self) -> t.Self:
        s = self.as_dict()
        o = other.as_dict()

        for k, v in s.items():
            if not v:
                s[k] = o.get(k, None)

        return self.__class__(**s)

    def as_dict(self):
        return dataclasses.asdict(self)


def to_language_code(s: str | None) -> str | None:
    if s is None:
        return None
    if "en" in s.lower():
        return "en"

    if "ru" in s.lower():
        return "ru"

    return s
