"""Detection of person names in free text (GDPR, Issue #59).

``pseudonymize.mask_text`` only hides the names *known from the source system* (the requesters
GLPI knows). Signatures ("Sophie Lanterval") and people quoted in a message ("le poste de
Mathieu") are not known: this module finds them. Three detectors share one interface, a function
``text -> list of (start, end)`` character spans, so that they can be compared on the same cases
(``scripts/evaluate_name_masking.py``) and combined:

- :func:`rule_spans`: rules on the layout of a message (name after a closing formula, after a
  greeting or a civility title, last line made of a name only). No dependency, instant, but blind
  to a name in the middle of a sentence.
- :func:`first_name_spans`: a capitalised word from a list of common French first names (with the
  surname that follows). Finds "le poste de Mathieu", needs no model, but only knows first names.
- :class:`NerDetector`: the French spaCy model (``fr_core_news_sm``), label ``PER``. Finds names
  in the body, but needs the optional dependency group ``ner`` and misses some invented names.
- :func:`combined_spans`: union of both, plus propagation (a name found once is hidden everywhere
  else in the same text). This is the detector retained, see docs/donnees/masquage-noms.md.

Spans are replaced by ``[NAME]`` (convention of ``src/data/tags.py``). Nothing here logs text.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any

from src.data.first_names import AMBIGUOUS, FIRST_NAMES

PERSON = "[NAME]"
Span = tuple[int, int]
Detector = Callable[[str], list[Span]]

SPACY_MODEL = "fr_core_news_sm"

_UP = "A-ZÀ-ÖØ-Þ"
_LOW = "a-zß-öø-ÿ"
# "Sophie", "Jean-Pierre", "O'Neil", "DUPONT": a capitalised word, or an upper-case word.
_WORD = rf"(?:[{_UP}][{_LOW}]+(?:[-'’][{_UP}]?[{_LOW}]+)*|[{_UP}]{{2,}}(?:-[{_UP}]{{2,}})*)"
_PARTICLE = r"(?:de|du|des|d['’]|van|von|le|la|el|di)"
_HSPACE = r"[ \t]+"


def _phrase(max_words: int) -> str:
    """One name of 1 to ``max_words`` words, with optional particles ("de la Fontaine")."""
    extra = rf"(?:{_HSPACE}(?:{_PARTICLE}{_HSPACE})*{_WORD}){{0,{max_words - 1}}}"
    return rf"{_WORD}{extra}"


# Capitalised words that are not names: they start a name-like line or follow a greeting.
_NOT_A_NAME = frozenset(
    """
    bonne bon pouvez pourriez pourrait pouvons dois doit alerte application ajout mot écran ecran
    demande transfert délai delai impression compta wifi commun complément complement
    modalités modalites marketing disk impossible problème probleme erreur
    monsieur madame mademoiselle messieurs mesdames tous toutes tout support service services
    equipe équipe direction departement département responsable comptabilité comptabilite
    cabinet société societe agence pharmacie clinique ateliers maison transports boulangerie
    imprimerie menuiserie négoce negoce bureau helpdesk informatique technique commercial
    bonjour bonsoir merci cordialement salut hello coucou envoyé envoye sent cc objet
    windows microsoft office teams outlook excel word powerpoint onedrive sharepoint exchange
    azure google chrome firefox edge zoom vpn linux ubuntu debian apple android iphone ipad
    mac macos update server serveur active directory lundi mardi mercredi jeudi vendredi
    samedi dimanche janvier février fevrier mars avril mai juin juillet août aout septembre
    octobre novembre décembre decembre urgent important fwd re tr
    """.split()
)

try:  # list of French function words shipped with spaCy (optional dependency)
    from spacy.lang.fr.stop_words import STOP_WORDS as _FRENCH_STOP_WORDS
except ImportError:  # pragma: no cover - spaCy not installed, the NER detector is unusable anyway
    _FRENCH_STOP_WORDS = frozenset()

_CLOSING = (
    r"(?:(?:bien\s+)?cordialement|cdlt|bien\s+à\s+vous|bien\s+à\s+toi|salutations"
    r"(?:\s+distinguées)?|amicalement|respectueusement|bonne\s+(?:journée|soirée|fin\s+de\s+journée)"
    r"|merci(?:\s+d['’]avance|\s+beaucoup|\s+pour\s+votre\s+aide)?|à\s+bientôt|sincères\s+salutations)"
)
_CIVILITY = r"(?:(?:M\.|Mr|Mme|Mlle|Monsieur|Madame|Mademoiselle|Dr|Docteur)[ \t]+)?"

# 1. Name on the line that follows a closing formula (or on the same line after it).
_SIGNATURE_RES = (
    re.compile(
        rf"^[ \t]*{_CLOSING}[ \t]*[,.!]*[ \t]*\n(?:[ \t]*\n)?[ \t]*{_CIVILITY}"
        rf"(?P<name>{_phrase(4)})[ \t]*$",
        re.IGNORECASE | re.MULTILINE,
    ),
    re.compile(
        rf"^[ \t]*{_CLOSING}[ \t]*,[ \t]*{_CIVILITY}(?P<name>{_phrase(4)})[ \t]*$",
        re.IGNORECASE | re.MULTILINE,
    ),
)
# IGNORECASE above makes [A-Z] match everything: the case of the name is checked afterwards.
_CAPITALISED = re.compile(rf"^{_WORD}(?:{_HSPACE}(?:{_PARTICLE}{_HSPACE})*{_WORD})*$")

# 2. Name after a greeting ("Bonjour Pierre,") or a civility title ("M. Dupont").
_GREETING_RE = re.compile(
    rf"\b(?:Bonjour|Bonsoir|Salut|Hello|Coucou|Cher|Chère)[ \t]+{_CIVILITY}(?P<name>{_phrase(2)})"
)
_TITLE_RE = re.compile(
    rf"\b(?:M\.|Mr|Mme|Mlle|Monsieur|Madame|Mademoiselle|Dr|Docteur)[ \t]+(?P<name>{_phrase(2)})"
)
# 3. Last line of the text made of a name only (portal forms: the author signs alone).
_LAST_LINE_RE = re.compile(
    rf"(?:^|\n)[ \t]*(?P<name>{_WORD}(?:{_HSPACE}{_WORD}){{1,2}})[ \t]*\s*\Z"
)


def _acceptable(name: str) -> bool:
    """False when a word of the candidate is a known non-name (service, product, month...)."""
    if "[" in name or "]" in name:  # already a placeholder
        return False
    words = re.split(r"[ \t]+", name)
    return not any(w.lower().strip(".,") in _NOT_A_NAME for w in words)


def rule_spans(text: str) -> list[Span]:
    """Names found from the layout of the message (signature, greeting, title, last line)."""
    spans: list[Span] = []

    def add(match: re.Match[str], *, check_case: bool = False) -> None:
        name = match["name"]
        if check_case and not _CAPITALISED.match(name):
            return
        if _acceptable(name):
            spans.append((match.start("name"), match.end("name")))

    for pattern in _SIGNATURE_RES:
        for match in pattern.finditer(text):
            add(match, check_case=True)
    for match in _GREETING_RE.finditer(text):
        add(match)
    for match in _TITLE_RE.finditer(text):
        add(match)
    last = _LAST_LINE_RE.search(text)
    if last:
        add(last)
    return _merge(spans)


_CUES = frozenset(
    "de d' d’ à pour avec chez par vers prévenir prévenez contacter appeler voir bonjour salut "
    "hello cher chère merci m. mme dr".split()
)
_TOKEN_RE = re.compile(rf"{_WORD}")


def first_name_spans(text: str) -> list[Span]:
    """Capitalised common first names, extended to the capitalised surname that follows.

    An ambiguous first name ("Rose", "Olive") is only taken after a cue ("de", "avec",
    "Bonjour"...) or when a surname follows, so that "la carte rose" or "Olive est..." stay.
    """
    spans: list[Span] = []
    for match in _TOKEN_RE.finditer(text):
        word = match.group()
        # "Jean-Pierre": every part must be a first name; "DUPONT" style is not a first name list.
        parts = word.split("-")
        if not all(part in FIRST_NAMES for part in parts):
            continue
        end = match.end()
        surname = re.match(rf"[ 	]+(?:{_PARTICLE}[ 	]+)*{_WORD}", text[end:])
        follows = None
        if surname and _acceptable(surname.group().strip()):
            follows = surname.group()
        if any(part in AMBIGUOUS for part in parts):
            before = re.search(r"([^\s]+)[ 	]*$", text[: match.start()])
            cued = bool(before) and before.group(1).lower().rstrip(",") in _CUES
            if not cued and follows is None:
                continue
        spans.append((match.start(), end + (len(follows) if follows else 0)))
    return _merge(spans)


class NerDetector:
    """French spaCy model, ``PER`` entities. The model is loaded on the first call (lazy).

    Only the components needed by the entity recogniser are kept (no parser, no lemmatiser),
    which halves the time per text. Raises :class:`NerUnavailableError` if spaCy or the model is
    not installed (``uv sync --group ner``).
    """

    def __init__(self, model: str = SPACY_MODEL) -> None:
        self._model = model
        self._nlp: Any = None

    def load(self) -> Any:
        """Load the model now (and fail now if it is missing), instead of at the first text."""
        if self._nlp is None:
            try:
                import spacy

                self._nlp = spacy.load(
                    self._model,
                    exclude=["parser", "senter", "lemmatizer", "attribute_ruler", "morphologizer"],
                )
            except (ImportError, OSError) as error:
                raise NerUnavailableError(
                    "spaCy et le modèle français ne sont pas installés : "
                    "uv sync --group ner (voir docs/donnees/masquage-noms.md)"
                ) from error
        return self._nlp

    def __call__(self, text: str) -> list[Span]:
        if not text.strip():
            return []
        spans: list[Span] = []
        for ent in self.load()(text).ents:
            if ent.label_ != "PER" or "[" in ent.text or "]" in ent.text:
                continue
            start, end = ent.start_char, ent.end_char
            # The model sometimes includes the title ("M. Dupont"): keep the title, hide the name.
            title = re.match(r"(?:M\.|Mr|Mme|Mlle|Monsieur|Madame|Dr)[ \t]+", ent.text)
            if title:
                start += title.end()
            if (
                end > start
                and _acceptable(text[start:end])
                and not _looks_like_a_verb(text, start, end)
            ):
                spans.append((start, end))
        return _merge(spans)


_INVERSION_RE = re.compile(r"-(?:t-)?(?:vous|tu|nous|je|il|elle|on|ils|elles|moi|toi|lui)")


def _looks_like_a_verb(text: str, start: int, end: int) -> bool:
    """The model tags sentence-initial words ("Pouvez-vous", "Bonne journée") as people."""
    word = text[start:end]
    if " " in word:
        return False
    if _INVERSION_RE.match(text, end):
        return True
    return word.lower() in _FRENCH_STOP_WORDS or word.lower() in _NOT_A_NAME


class NerUnavailableError(RuntimeError):
    """The optional named-entity dependencies are missing."""


def propagate(text: str, spans: Iterable[Span]) -> list[Span]:
    """Extend the spans to every other occurrence of a detected name word, same case.

    ``Sophie Lanterval`` found in the signature also hides "Sophie" at the start of the message.
    Case-sensitive on purpose: a name found as "Rose" does not hide the colour "rose".
    """
    spans = list(spans)
    words = {
        w
        for start, end in spans
        for w in re.findall(_WORD, text[start:end])
        if len(w) >= 3 and w.lower() not in _NOT_A_NAME
    }
    for word in words:
        for match in re.finditer(rf"(?<!\w){re.escape(word)}(?!\w)", text):
            spans.append((match.start(), match.end()))
    return _merge(spans)


def combined_spans(text: str, ner: Detector | None = None) -> list[Span]:
    """Rules + first names + named-entity model + propagation (the model is optional)."""
    spans = rule_spans(text) + first_name_spans(text)
    if ner is not None:
        spans = spans + ner(text)
    return propagate(text, _merge(spans))


def _merge(spans: Iterable[Span]) -> list[Span]:
    merged: list[Span] = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def apply_spans(text: str, spans: Iterable[Span], placeholder: str = PERSON) -> tuple[str, int]:
    """Replace the spans by the placeholder; return the new text and the number of spans."""
    out: list[str] = []
    last = 0
    count = 0
    for start, end in _merge(spans):
        if text[max(start - 1, 0) : start] == "[" and text[end : end + 1] == "]":
            continue  # inside a placeholder such as [NAME]: already masked
        out.append(text[last:start])
        out.append(placeholder)
        last = end
        count += 1
    out.append(text[last:])
    return "".join(out), count


def build_detector(use_ner: bool = True) -> Detector:
    """The detector of the pipeline: rules + propagation, plus the NER model when ``use_ner``.

    Reusable before any external call (LLM, Groq): ``mask_text`` of a
    :class:`~src.data.pseudonymize.Pseudonymizer` built with this detector hides the names.
    With ``use_ner`` the model is loaded here, so a missing dependency stops the run at once
    (:class:`NerUnavailableError`) instead of after the first ticket: for personal data, failing
    is safer than silently masking less.
    """
    ner = NerDetector() if use_ner else None
    if ner:
        ner.load()
    return lambda text: combined_spans(text, ner)
