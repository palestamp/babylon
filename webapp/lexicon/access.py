"""What a Lexicon account may do. Opening the dictionaries at all is `lexicon.open_lexicon` (`webapp/access.py`);
the words are shared by everyone and only change by `import_lexicon`, and what a person saves or looked up is their
own. The "Lexicon user" group (migration `0002_roles`) opens them and may ask Google for a translation the open
sources lack, which is stored for everyone:

- "Lexicon user" searches, saves words and asks Google Translate (when a key is configured).

A superuser (the owner) has every permission."""

OPEN_LEXICON = "lexicon.open_lexicon"
ADD_MACHINE_TRANSLATION = "lexicon.add_machinetranslation"  # ask Google for a missing translation

USER_GROUP = "Lexicon user"
GROUPS = {USER_GROUP: ("open_lexicon", "add_machinetranslation")}
