from dataclasses import dataclass
import dataclasses
import typing as t


@dataclass
class BookInfo:
    isbn: t.Optional[str] = None
    title: t.Optional[str] = None
    description: t.Optional[str] = None
    author: t.Optional[str] = None
    publisher: t.Optional[str] = None
    publish_year: t.Optional[int] = None
    first_publish_year: t.Optional[int] = None
    language_code: t.Optional[str] = None
    number_of_pages: t.Optional[int] = None
    goodreads_id: t.Optional[str] = None
    image_link: t.Optional[str] = None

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


class ParseError(Exception):
    """A remote response did not have the shape we expected."""
