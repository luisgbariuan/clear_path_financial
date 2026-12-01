"""Find a model's quote in the source text, with code.

This is the system's independent check that evidence exists: a quote the
model returns is only trusted once it's found in the text the reviewer
supplied. Three tiers, strictest first:

  exact       the quote appears character for character
  normalized  it appears after folding Unicode forms, dashes, quotes,
              whitespace, and case ("19.99%-27.99%" vs "19.99%–27.99%")
  fuzzy       a close match (similarity >= 0.9) whose numbers are
              IDENTICAL, so "17.99%" can never match "19.99%"
              (skipped for paragraphs over 4,000 characters)

Callers always store the matched span from the SOURCE, never the model's
version, so what a reviewer sees is real text.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from enum import StrEnum

FUZZY_THRESHOLD = 0.9
# Paragraphs longer than this are searched exactly only. The close-match search
# costs time in proportion to the paragraph, and real ad paragraphs are far shorter.
FUZZY_MAX_CHARS = 4000
_DASHES = "‐‑‒–—―−"
_SINGLE_QUOTES = "‘’‚‛′"
_DOUBLE_QUOTES = "“”„‟″"
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


class MatchTier(StrEnum):
    EXACT = "exact"
    NORMALIZED = "normalized"
    FUZZY = "fuzzy"


@dataclass(frozen=True)
class Match:
    tier: MatchTier
    start: int  # offsets into the ORIGINAL text
    end: int
    text: str  # the original span: what gets stored and shown


def _fold_char(ch: str) -> str:
    ch = unicodedata.normalize("NFKC", ch)
    if ch in _DASHES:
        return "-"
    if ch in _SINGLE_QUOTES:
        return "'"
    if ch in _DOUBLE_QUOTES:
        return '"'
    return ch.casefold()


def normalize(text: str) -> tuple[str, list[int]]:
    """Fold the text and keep, for each folded character, its original index.

    Runs of whitespace become one space. The index map lets a match found in
    the folded text be cut out of the original text exactly.
    """
    out: list[str] = []
    index: list[int] = []
    for i, ch in enumerate(text):
        if ch.isspace():
            if out and out[-1] == " ":
                continue
            out.append(" ")
            index.append(i)
            continue
        for folded in _fold_char(ch):
            out.append(folded)
            index.append(i)
    return "".join(out), index


def numbers(text: str) -> list[str]:
    """Every number in the text, thousands separators removed ("$2,000" -> "2000")."""
    return [n.replace(",", "") for n in _NUMBER.findall(text)]


# A number that states a credit term: money, a percentage, or a length of time.
# Years, phone numbers, and reference numbers don't match.
_NUM = r"\d+(?:[.,]\d+)*"
_UNIT = (r"(?:%|percent\b|(?:business\s+)?days?\b|months?\b|mos?\b|years?\b|yrs?\b|weeks?\b"
         r"|hours?\b|hrs?\b|minutes?\b|mins?\b)")
_FIGURE = re.compile(rf"\$\s?({_NUM})|({_NUM})(?:\s?(?:-|–|—|to)\s?({_NUM}))?\s?-?{_UNIT}", re.IGNORECASE)


def figure_spans(text: str) -> list[tuple[int, int, str, list[str]]]:
    """The rates, amounts, and periods a text states, as (start, end, words, numbers).

    "$2,000" -> (..., "$2,000", ["2000"]); "24 to 60 months" -> (..., "24 to 60 months", ["24", "60"]).
    """
    return [(m.start(), m.end(), m.group(0), [g.replace(",", "") for g in m.groups() if g])
            for m in _FIGURE.finditer(text)]


def figures(text: str) -> list[tuple[str, list[str]]]:
    """The same, without positions: (words, numbers)."""
    return [(words, values) for _, _, words, values in figure_spans(text)]


def _span(text: str, index: list[int], start: int, end: int) -> tuple[int, int]:
    """Map a [start, end) range in folded text back to the original text."""
    return index[start], index[end - 1] + 1


def locate(quote: str, text: str) -> Match | None:
    """Find `quote` in `text`, or return None."""
    quote = quote.strip()
    if not quote:
        return None

    pos = text.find(quote)
    if pos >= 0:
        return Match(MatchTier.EXACT, pos, pos + len(quote), quote)

    norm_text, index = normalize(text)
    norm_quote, _ = normalize(quote)
    norm_quote = norm_quote.strip()
    pos = norm_text.find(norm_quote)
    if pos >= 0:
        start, end = _span(text, index, pos, pos + len(norm_quote))
        return Match(MatchTier.NORMALIZED, start, end, text[start:end])

    return _fuzzy(norm_quote, norm_text, index, text)


def _fuzzy(norm_quote: str, norm_text: str, index: list[int], text: str) -> Match | None:
    """Best window of similar length; accepted only if its numbers match exactly."""
    n = len(norm_quote)
    if n == 0 or not norm_text or len(norm_text) > FUZZY_MAX_CHARS:
        return None
    want_numbers = numbers(norm_quote)
    quote_letters = Counter(norm_quote)
    shortest, longest = max(1, n - n // 10 - 2), n + n // 10 + 2
    best: tuple[float, int, int] | None = None
    # Try windows a little shorter and longer than the quote, starting at each
    # word boundary.
    starts = [0] + [i + 1 for i, ch in enumerate(norm_text) if ch == " "]
    for start in starts:
        # A cheap test first, so a long paragraph doesn't cost seconds: two texts
        # can't be 90% alike unless they share about 90% of their letters. Count
        # the letters the quote shares with the longest window from here; that
        # caps the similarity of every window from this start. Most starts stop
        # at this line, and the result is the same as scoring them all.
        shared = sum((quote_letters & Counter(norm_text[start:start + longest])).values())
        if 2 * shared / (n + min(shortest, len(norm_text) - start)) < FUZZY_THRESHOLD:
            continue
        for length in range(shortest, longest + 1):
            end = min(len(norm_text), start + length)
            window = norm_text[start:end]
            ratio = SequenceMatcher(None, norm_quote, window, autojunk=False).ratio()
            if best is None or ratio > best[0]:
                best = (ratio, start, end)
    if best is None or best[0] < FUZZY_THRESHOLD:
        return None
    _, start, end = best
    while end > start and norm_text[end - 1] == " ":
        end -= 1
    if numbers(norm_text[start:end]) != want_numbers:
        return None  # never let a fuzzy match change a number
    o_start, o_end = _span(text, index, start, end)
    return Match(MatchTier.FUZZY, o_start, o_end, text[o_start:o_end])


def find_in_asset(quote: str, sections: list, preferred_section: str) -> tuple[str, Match] | None:
    """Look in the named section first, then the rest of the asset (in order).

    Returns (section_id, match), or None if the quote is nowhere in the asset.
    """
    ordered = sorted(sections, key=lambda s: s.id != preferred_section)
    for section in ordered:
        match = locate(quote, section.text)
        if match:
            return section.id, match
    return None
