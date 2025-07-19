import logging
import os
from typing import Optional, List
from collections import OrderedDict

from openai import OpenAI

from ..models import parse_tags, Book

logger = logging.getLogger(__name__)


class DescriptionImprover:
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.client = OpenAI(api_key=api_key)

    def improve_description(self, book: Book):
        if book.author and book.title:
            new_description = self._improve_description(
                original_description=book.description or "",
                book_author=book.author,
                book_title=book.title,
            )
            book.description = new_description
        return book

    def _improve_description(
        self,
        original_description: str,
        book_title: str = "",
        book_author: str = "",
    ) -> Optional[str]:
        new_description = self.generate_description(
            book_title=book_title, book_author=book_author
        )
        new_tags = self.improve_tags(
            original_description=original_description,
            book_title=book_title,
            book_author=book_author,
        )

        return f"{" ".join(new_tags)}\n{new_description}"

    def generate_description(
        self,
        book_title: str = "",
        book_author: str = "",
    ) -> Optional[str]:

        prompt = f"""
You are organizing a personal library. Write a brief, conversational description for a book without using dramatic adjectives or marketing speak.

DESCRIPTION STRUCTURE:
1. What it's about (1-2 sentences, just the basics)
2. The vibe/mood (atmospheric, funny, dark, cozy, etc.)
3. Good to know (pacing, writing style, content warnings if relevant)
4. Similar to (other books/authors for reference)

STYLE RULES:
- Write like you're telling a friend about the book
- No words like "masterpiece," "stunning," "brilliant," "unforgettable"
- Stick to facts and genuine impressions
- Keep it under 150 words total
- Mention series info if applicable

EXAMPLES:

Input: "The Fifth Season" by N.K. Jemisin
Output:
In a world where seismic catastrophes regularly destroy civilizations, people with the power to control earthquakes are both feared and enslaved. Follows three women whose stories eventually connect.

Vibe: Dark and intense, with fantastic worldbuilding. Anger as a driving force.

Good to know: Told in second-person POV for one character, which takes adjustment. First of a trilogy. Heavy themes including child abuse and systemic oppression.

Similar to: Ursula K. Le Guin's social SF, Robin Hobb's character depth

Input: "The House in the Cerulean Sea" by TJ Klune
Output:
A by-the-book caseworker for magical youth gets sent to evaluate six unusual children and their guardian on a remote island. Found family story with romance subplot.

Vibe: Cozy and hopeful, like a warm hug. Light humor throughout.

Good to know: Very low stakes, character-driven. Predictable but that's part of the comfort. Quick read.

Similar to: Becky Chambers' Wayfarers series, Terry Pratchett's lighter works

Now describe this book:
Title: {book_title}
Author: {book_author}
"""

        response = self.client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {
                    "role": "system",
                    "content": "You are a skilled book editor and librarian.",
                },
                {"role": "user", "content": prompt},
            ],
            max_tokens=800,
            temperature=0.7,
        )

        return response.choices[0].message.content

    def improve_tags(
        self,
        original_description: str,
        book_title: str = "",
        book_author: str = "",
    ) -> List[str]:
        existing_tags = parse_tags(original_description)
        tags_to_preserve = {
            "#1s",
            "#2s",
            "#3s",
            "#4s",
            "#5s",
            "#dnf",
            "#gift",
        }.intersection(existing_tags)

        prompt = f"""
You are a librarian assistant that assigns hierarchical tags to books. Given a book title and author, generate tags that represent the hierarchical categorization from broad to specific.

TAGGING RULES:
1. All tags should be in the beginning of the text.
2. Tags MUST contain either `#fiction` or `#non-fiction` among other tags.
4. Output flat tags with # prefix (e.g., #economics not economics/finance)
5. Include parent and child tags separately (e.g., #non-fiction #psychology #behavioral-psychology)
6. Use lowercase with hyphens for multi-word tags
7. Generate 2-3 complete hierarchical paths, listing all levels as separate tags
8. No duplicates in final output

MAIN CATEGORIES:
- fiction (genres: sci-fi, fantasy, mystery, literary, historical, romance, thriller)
- non-fiction (business, self-help, biography, history, science, philosophy, psychology)
- academic (economics, computer-science, mathematics, physics, biology, sociology, political-science)
- reference (textbook, handbook, encyclopedia, guide)

EXAMPLES:

Input: "The Wealth of Nations" by Adam Smith
Output: #academic #economics #classical-economics #non-fiction #philosophy #political-economy

Input: "Thinking, Fast and Slow" by Daniel Kahneman
Output: #non-fiction #psychology #behavioral-psychology #academic #economics #behavioral-economics

Input: "The Lord of the Rings" by J.R.R. Tolkien
Output: #fiction #fantasy #epic-fantasy #adventure #quest

Input: "A Brief History of Time" by Stephen Hawking
Output: #non-fiction #science #cosmology #academic #physics #theoretical-physics

Input: "Zero to One" by Peter Thiel
Output: #non-fiction #business #startups #innovation #entrepreneurship

Now tag this book:
Title: {book_title}
Author: {book_author}
"""

        response = self.client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[
                {
                    "role": "system",
                    "content": "You are a skilled book editor and librarian.",
                },
                {"role": "user", "content": prompt},
            ],
            max_tokens=800,
            temperature=0.7,
        )

        new_tags = parse_tags(response.choices[0].message.content)

        all_tags = list(tags_to_preserve) + new_tags
        return list(
            OrderedDict.fromkeys(all_tags)
        )  # remove duplicates preserving order
