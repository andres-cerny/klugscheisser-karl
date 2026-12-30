"""Name normalisation for matching athletes across sources.

Handles umlauts (Müller / Mueller / Muller), accents (Mériguet), hyphens (Lena-Marie),
and case. Aliases are stored in both the accent-stripped and the German-transliterated form,
so a query in either spelling hits an exact alias; typos fall through to trigram search.
"""

from __future__ import annotations

import re
import unicodedata

_GERMAN = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})
_NON_WORD = re.compile(r"[^a-z0-9 ]+")
_SPACES = re.compile(r"\s+")


def strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.replace("ß", "ss"))
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def normalize(text: str) -> str:
    """'Lena-Marie Lütz' -> 'lena marie lutz'."""
    folded = strip_accents(text).lower().replace("-", " ").replace("'", "")
    return _SPACES.sub(" ", _NON_WORD.sub(" ", folded)).strip()


def german_transliteration(text: str) -> str:
    """'Müller' -> 'Mueller' (how the name is spelled where umlauts are unavailable)."""
    return text.translate(_GERMAN)


def name_variants(full_name: str) -> set[str]:
    """All normalised spellings we index for a name."""
    variants = {normalize(full_name), normalize(german_transliteration(full_name))}
    parts = normalize(full_name).split()
    if len(parts) >= 3:  # 'lena marie lutz' -> also 'lena lutz'
        variants.add(f"{parts[0]} {parts[-1]}")
    return {v for v in variants if v}
