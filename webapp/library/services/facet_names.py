"""Names for groups of books: the words that set a group apart from the rest of the library."""

import math
import re
from collections import Counter

WORD = re.compile(r"[^\W\d_]{4,}")
NAME_WORDS = 3
# A word must appear in at least this share of a group's books (and in two books) to name it
MIN_GROUP_SHARE = 0.05


def _words(text: str) -> set[str]:
    return set(WORD.findall(text.lower()))


def facet_names(groups: list[list[str]]) -> list[str]:
    """One name per group of book texts: its `NAME_WORDS` most distinctive words, or "" if nothing stands out.

    A word scores `p * ln(p / q)`: p is the share of the group's books that use it, q the share of all books. Words
    common to the whole library (articles, "novel") get q close to p and score near zero, so no stopword list is
    needed, in any language.
    """
    documents = [[_words(text) for text in group] for group in groups]
    total = sum(len(group) for group in documents)
    overall: Counter[str] = Counter(word for group in documents for words in group for word in words)
    names = []
    for group in documents:
        size = len(group)
        in_group: Counter[str] = Counter(word for words in group for word in words)
        floor = max(2, math.ceil(MIN_GROUP_SHARE * size))
        scored = {
            word: (count / size) * math.log((count / size) / (overall[word] / total))
            for word, count in in_group.items()
            if count >= floor
        }
        best = sorted(scored, key=lambda word: (-scored[word], word))[:NAME_WORDS]
        names.append(" · ".join(word.capitalize() for word in best))
    return names
