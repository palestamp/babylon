# Lexicon

Dictionaries, one per language, the words a person saves from them, and their review by spaced repetition. Dutch: Dutch ⇄ English and Russian in one search box, the article (de/het) of every noun, every verb conjugated. English: for reading hard books (Faulkner, McCarthy, philosophy), so rare and dialect words and how they are used: definitions with register labels and dated quotations, Russian, synonyms, etymology, Webster's 1913 and quotations from elsewhere that hold the word. Personal, non-commercial use (it shapes the sources' licences). The app was `dutch` until `migrations/0003_from_dutch`.

## Dictionaries (`dictionaries.py`)

- The registry: `slug` (the URL segment and its database alias), `language`, `translations`, `searched`, `placeholder`, `guesses`. A new one needs a `DATABASES` entry, `migrate --database <slug>` in `docker/entrypoint.sh` and `scripts/dev-reset.sh`, an importer, and `templates/lexicon/words/<slug>.html` (extends `word.html`) and `credits/<slug>.html`.
- All share the same word tables, one SQLite file each. Services and views take the `Dictionary` and query words with `.using(dictionary.slug)`; the router (`routers.py`) only decides migrations and relations (`hints={"words": True}` for SQL meant for the word databases).

## Pages

- `/lexicon/` opens the dictionary used last (session). Header tabs: one per dictionary, then "saved" and "review" (with the count of words due, `#lexicon-due`; `review.standing`, on every page, swapped out of band after an answer, a save or a note).
- Search (`/lexicon/<dictionary>/?q=`): Cyrillic is Russian; anything else is looked up as the dictionary's language (the lemma or any inflected form: `liep` → lopen) and, in Dutch, as English at once; nothing found → words starting with it. Where the dictionary `guesses` (English), a result found by another spelling says which (`o'er`), and a miss is also read as a dropped g (fightin → fighting), a possessive (ragman's) or a compound (`bonewhite` → `bone-white` if a word, else bone + white; a hyphen says where to split), shown as "maybe". Typing swaps `#lexicon-results` by HTMX (`HX-Target`), pushing the URL. "Looked up lately" (`Lookup`, the latest 100 per person and dictionary) holds only words opened from the results: their links carry `?from=search`, which the word page records. Searching alone records nothing (typing searches half-words).
- A word (`…/w/<lemma>/<pos>/`; the lemma may hold a slash, so the `save`, `note` and `translate` routes come first in `urls.py`). Dutch: article, plural, diminutive, verb class, perfect auxiliary, English and Russian meanings, examples, the conjugation (`services/conjugation.py`, Dutch only), adjective forms. English: IPA, how common (from `rank`), principal parts, meanings with labels and their quotations (the first shown, the rest folded), Russian, synonyms (with Webster's synonym lines), Webster's usage notes, its meanings (folded), other spellings, etymology (folded), "Seen in" (`services/quotations.py`: five quotations from other words' entries holding the word or its inflections).
- Saving: the save button swaps itself and brings the note field (`partials/keep.html`); forgetting a word with a note or history asks first (`SavedWord.forget_warning`). Save and Forget are separate and replay-safe: Save posts `intent=save` (get-or-create), Forget posts the row's pk and `version`; a note posts `seen`, the `note_version` it was typed over. A stale one writes nothing and keeps the draft. A volume is one dictionary's saved words (`…/saved/`, switched at the top).
- The planner's look, mobile-first, its own `static/lexicon/css/lexicon.css`; the article is the one colour (de ink-blue, het the accent). The conjugation table scrolls inside its box on a phone.

## Review (`services/review.py`, the database side; `services/memory.py`, the maths, no Django, a test enforces it)

- `…/<dictionary>/review/`: one card at a time, word (without its article) → meanings, "forgot" or "knew it". **A session is one dictionary's**: Dutch and English are never mixed, in a queue or a count.
- Every saved word is reviewed: saving makes it due tomorrow (`SavedWord.due_on`; the page says "first review tomorrow", and the saved page names the next day when nothing is due), forgetting it drops its history. A word the import dropped isn't queued or counted.
- FSRS-6 with its default weights and two grades (Again, Good): `stability` and `difficulty` per word, aimed at 90% recall, so the interval is the stability in days (1 to 365). Days are calendar days in `TIME_ZONE`, which is why the `fsrs` package (24-hour days) isn't used; `tests/test_memory.py` holds its values.
- A forgotten word stays due today and goes to the back of the queue. Only a day's first answer changes `stability`/`difficulty`. An answer carries `seen` (the card's `reviewed_at`), so a double tap or a stale page is ignored.
- Every answer is a `Review` row; keep them: the statistics read them, and another algorithm or fitted weights would be computed from them.
- `…/<dictionary>/stats/` (`services/stats.py`, one dictionary's like a session; reached from the review and saved pages, as a sixth tab doesn't fit a phone): recall, words likely known now, words reviewed and coming up by day (14 days each way), recall by the days since the last review, words by interval, words forgotten most. A word counts once a day, by that day's first answer; its first ever review is kept out of the recall compared with the 90% aim. No JavaScript: every number is on the page.

## Where rows live

- Words (`Entry`, `Gloss`, `Form`, `Note`, `Example`, `Term`, and the FTS5 index `lexicon_example_fts` over the examples, which the import rebuilds): the dictionary's database (`dutch.sqlite3` / `english.sqlite3`; `DUTCH_DATABASE_PATH`, `ENGLISH_DATABASE_PATH`), replaced whole by the import, never backed up.
- People's rows (`SavedWord`, `Review`, `Lookup`) and `MachineTranslation` live in the main database, carry `dictionary`, and name a word by `lemma` + `pos` (unique, stable across imports); no foreign key crosses. A saved word the import dropped stays listed and can be forgotten.
- Tests touching words use `databases = {"default", DATABASE}` (`tests/sources.DutchCase` and `tests/english_sources.EnglishCase` build tiny dictionaries from real-format fixtures through the real importers); query budgets count both connections.

## Import (`importer/`, `manage.py import_lexicon <dictionary> [--refresh|--offline] [--molex zip] [--sources dir]`)

- `base.py` is what every build shares (batched writes, meanings from several sources, search terms, the Russian sources, rank); `download.py` fetches into `LEXICON_SOURCES_DIR` (`.part` then rename), before the build's single transaction.
- A build is checked inside its transaction (`Builder.verify`): a required source that gave nothing, or any `coverage()` count under 90% of the last build's (unless `--allow-shrink`), raises `ImportRejected` and keeps the old words. A new source needs `expect`/`accept` and a `reading(path)` block.
- Dutch (`dutch.py`, its docstring has the order; ~500 MB of downloads, ~1 min, ~700 MB RAM with Molex): English Wiktionary's Dutch entries (kaikki.org; the backbone), GiGaNT-Molex (article wins; adds only nouns Wiktionary lacks, ~139k compounds, for their article), Dutch Wiktionary (auxiliary, compounds, simple forms), Russian Wiktionary + WikDict (Russian meanings, best source first, weak ones only to fill a gap; `Term`s for en/ru search), the frequency list (`rank`).
- GiGaNT-Molex: INT licence (non-commercial, login-gated): the owner downloads it by hand (`GiGaNT-Molex_2.0.zip`, found by name in the sources folder, or `--molex`); never commit it, never put it in the image. The release nests `Data/molex_<date>.tsv.zip`; columns: lemma id, lemma, lemma POS with gender, form id, form, form tag (`molex.py`, `MolexFormatError` otherwise). Molex lists word forms and abbreviations as nouns (`heb`, `ME`): `DutchBuilder.molex_only` keeps them out.
- kaikki marks per-language files deprecated: if the English edition's Dutch or English file goes, filter the full raw dump on `lang_code` (the English reader already does).
- Webster's 1913 (`gcide.py`, English only; GPL, downloaded at import, never committed or in the image): only paragraphs from the 1913 text. Its meanings and synonym lines are `Note`s beside Wiktionary's, a usage note goes on every word it compares, and a word or part of speech only Webster has becomes an entry with Webster's meanings as glosses (source `webster`). Matched by `key` and part of speech.
- English (`english.py`, parser `english_wiktionary.py`; ~900 MB of downloads, the Russian file shared with Dutch): a word's lines are adjacent, so it is read and written a word at a time, keeping nothing per entry in memory. Bare surnames, given names and places are dropped (`_PROPER`). A sense that only points at another word becomes a `Form` of it (source `wiktionary-of`, not counted for `rank`), or an entry if that word is missing. Russian: the entries' own translation tables, then the Russian Wiktionary and WikDict.
- Known noise: WikDict/reverse Russian for rarer meanings (`zaal` → "седло"); the auxiliary comes from Dutch Wiktionary's pages reconciled with meaning tags (`wiktionary.auxiliaries`); unknown → no perfect shown, never guessed. A verb without a table gets `conjugation.generate` (regular weak pattern, labelled).
- Keys (`normalize.key`) fold case, accents, ё and Russian stress, never the breve (й).

## Google Translate (`services/google.py`)

Off without `GOOGLE_TRANSLATE_API_KEY` (set in the runtipi-appstore repo). Offered only for a word with no meaning in English or Russian (never the dictionary's own language); stored in `MachineTranslation` for everyone; shown with Google's attribution link as its terms require.

## Access and roles

Needs `lexicon.open_lexicon` (on `SavedWord.Meta`). Role "Lexicon user" (`migrations/0002_roles`, `access.py`): `open_lexicon` + `add_machinetranslation` (ask Google). Each person sees only their own saved words and lookups.
