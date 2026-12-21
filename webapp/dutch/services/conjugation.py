"""A verb's conjugation table, from its forms (tags as wiktextract gives them), or generated for a regular verb that
has none. Pure: no Django, so it is tested on its own.

The table shows what a learner needs: present and past for ik / jij / hij / wij, the perfect with its auxiliary, the
participles and the imperative. Archaic, Flemish, formal and subjunctive forms are left out; a separable verb is shown
as in a main clause (`ik bel op`), with its subordinate-clause form beside it (`dat ik opbel`)."""

from collections.abc import Iterable
from dataclasses import dataclass, field

_LEFT_OUT = frozenset(
    {
        "archaic",
        "Flanders",
        "colloquial",
        "majestic",
        "subjunctive",
        "formal",
        "dated",
        "obsolete",
        "rare",
        "dialectal",
        "alternative",
        "perfect",
        "future",
        "conditional",
        "passive",
        "subordinate-clause",
    }
)
PERSONS = (
    ("ik", "first-person singular"),
    ("jij", "second-person singular"),
    ("hij / zij", "third-person singular"),
    ("wij / jullie / zij", "plural"),
)
_AUXILIARY = {
    "hebben": {"ik": "heb", "jij": "hebt", "hij / zij": "heeft", "wij / jullie / zij": "hebben"},
    "zijn": {"ik": "ben", "jij": "bent", "hij / zij": "is", "wij / jullie / zij": "zijn"},
}
_UNSTRESSED_PREFIXES = ("be", "ge", "her", "ver", "ont", "er")
_KOFSCHIP = set("tkfsp")  # 't kofschip: a stem ending in one of these (or ch) takes -te, -t
_VOWELS = set("aeiou")


@dataclass
class Row:
    person: str
    present: str
    past: str
    perfect: str
    subordinate: str = ""  # separable verbs: "dat ik opbel"


@dataclass
class Table:
    rows: list[Row] = field(default_factory=list)
    infinitive: str = ""
    present_participle: str = ""
    past_participle: str = ""
    imperative: str = ""
    auxiliary: str = ""
    generated: bool = False  # from the regular pattern, not from a source


def _pick(forms: list[tuple[str, frozenset[str]]], wanted: str, *, clause: str | None = None) -> str:
    want = frozenset(wanted.split())
    for form, tags in forms:
        if not want <= tags:
            continue
        if clause == "subordinate":
            if "subordinate-clause" in tags:
                return form
            continue
        if tags & _LEFT_OUT:
            continue
        return form
    return ""


def perfect(person: str, auxiliary: str, participle: str) -> str:
    """`heb / ben gelopen`; empty when the auxiliary isn't known (no guess: zijn is `ben geweest`, not `heb`)."""
    verbs = [_AUXILIARY[a][person] for a in auxiliary.split("/") if a in _AUXILIARY]
    return f"{' / '.join(verbs)} {participle}" if verbs and participle else ""


def build(infinitive: str, forms: Iterable[tuple[str, str]], auxiliary: str, *, separable: bool) -> Table | None:
    """The table of a verb from its (form, tags) pairs, or None if they hold no present tense."""
    tagged = [(form, frozenset(tags.split())) for form, tags in forms]
    table = Table(infinitive=infinitive, auxiliary=auxiliary)
    table.past_participle = _pick(tagged, "past participle")
    table.present_participle = _pick(tagged, "present participle") or _pick(tagged, "imperfect participle")
    table.imperative = _pick(tagged, "imperative")
    for person, tags in PERSONS:
        present = _pick(tagged, f"present {tags}")
        if not present and tags == "plural":
            # the plural present is the infinitive (wij celebreren), except in a separable verb's main clause
            present = _pick(tagged, "present plural first-person") or ("" if separable else infinitive)
        past = _pick(tagged, f"past {tags}")
        if not past and tags == "plural":
            past = _pick(tagged, "past plural first-person")
        row = Row(person, present, past, perfect(person, table.auxiliary, table.past_participle))
        if separable:
            sub = _pick(tagged, f"present {tags}", clause="subordinate")
            row.subordinate = f"dat {person.split(' / ')[0]} {sub}" if sub else ""
        table.rows.append(row)
    if not any(row.present for row in table.rows[:3]):  # the plural may be the infinitive, filled in above
        return None
    return table


def _stem(infinitive: str) -> str:
    """The stem of a regular verb: `werken` → werk, `maken` → maak, `bellen` → bel, `leven` → leef, `reizen` → reis."""
    stem = infinitive[:-2]
    if len(stem) >= 2 and stem[-1] == stem[-2] and stem[-1] not in _VOWELS:
        return stem[:-1]  # bellen → bel
    if stem.endswith("v"):
        stem = stem[:-1] + "f"
    elif stem.endswith("z"):
        stem = stem[:-1] + "s"
    # an open syllable before -en has a long vowel: maken → maak, lezen → lees (not after a diphthong or double vowel)
    if len(stem) >= 2 and stem[-2] in _VOWELS and stem[-1] not in _VOWELS:
        before = stem[-3] if len(stem) >= 3 else ""
        if before not in _VOWELS and stem[-2] in "aeou":
            stem = stem[:-1] + stem[-2] + stem[-1]
    return stem


def _prefixed(infinitive: str) -> bool:
    """Whether the verb starts with an unstressed prefix (no ge- in the participle): `betalen`, `verhuizen`, but not
    `bellen` or `beven`, where what follows isn't a verb of its own (too short, or a doubled consonant)."""
    for prefix in _UNSTRESSED_PREFIXES:
        rest = infinitive.removeprefix(prefix)
        if rest != infinitive and len(rest) >= 4 and not (rest[0] == rest[1] and rest[0] not in _VOWELS):
            return True
    return False


def generate(infinitive: str, auxiliary: str = "") -> Table | None:
    """The table of a regular (weak) verb by the rules: stem, -t, -de(n)/-te(n) by 't kofschip, ge- ... -d/-t.
    None for what the rules don't cover (not ending in -en, or a separable verb)."""
    if not infinitive.endswith("en") or " " in infinitive or len(infinitive) < 4:
        return None
    stem = _stem(infinitive)
    original = infinitive[:-2]
    voiceless = original[-1] in _KOFSCHIP or original.endswith("ch")  # leven → leefde: the v counts, not the f
    past_singular = stem + ("te" if voiceless else "de")
    ending = "t" if voiceless else "d"
    participle_core = stem if stem.endswith(ending) else stem + ending
    prefix = "" if _prefixed(infinitive) else "ge"
    table = Table(infinitive=infinitive, auxiliary=auxiliary, generated=True)
    table.past_participle = prefix + participle_core
    table.present_participle = infinitive + "d"
    table.imperative = stem
    third = stem if stem.endswith("t") else stem + "t"
    presents = {"ik": stem, "jij": third, "hij / zij": third, "wij / jullie / zij": infinitive}
    for person, _ in PERSONS:
        past = past_singular + "n" if person.startswith("wij") else past_singular
        table.rows.append(Row(person, presents[person], past, perfect(person, table.auxiliary, table.past_participle)))
    return table
