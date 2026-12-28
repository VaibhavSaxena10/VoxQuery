"""Amounts in a question, worked out by code instead of the model: "डेढ़ करोड़" and "1.5 crore" are 15000000.

Models misread Hindi fraction words (one read डेढ़ करोड़ as 2 crore), and the result looks perfectly plausible.
So the prompt states each amount as digits, and the critic checks that the SQL really uses that number.
"""
from __future__ import annotations

import re
import unicodedata

from sqlglot import exp, parse_one

UNITS = {
    100: "सौ sau",
    1_000: "हजार hazar hazaar thousand",
    100_000: "लाख lakh lakhs lac lacs",
    10_000_000: "करोड crore crores karod cr",
}
NUMBERS = {
    1: "एक ek one", 2: "दो do two", 3: "तीन teen three", 4: "चार char chaar four", 5: "पांच पाँच panch paanch five",
    6: "छह छः छ chhah cheh six", 7: "सात saat seven", 8: "आठ aath eight", 9: "नौ nau nine", 10: "दस das ten",
    15: "पंद्रह पन्द्रह pandrah fifteen", 20: "बीस bees twenty", 25: "पच्चीस pachees twenty-five", 30: "तीस tees thirty",
    40: "चालीस chalis forty", 50: "पचास pachas pachaas fifty", 60: "साठ saath sixty", 70: "सत्तर sattar seventy",
    75: "पचहत्तर pachhattar", 80: "अस्सी assi eighty", 90: "नब्बे nabbe ninety",
}
WHOLE = {1.5: "डेढ dedh derh", 2.5: "ढाई अढाई dhai dhaai adhai", 0.5: "आधा aadha half"}  # stand alone
SHIFT = {0.25: "सवा sava savaa", 0.5: "साढे saadhe sadhe sarhe", -0.25: "पौने paune"}     # "साढ़े तीन" = 3.5


def _index(groups: dict) -> dict[str, float]:
    return {word: value for value, words in groups.items() for word in words.split()}


_UNIT, _NUMBER, _WHOLE, _SHIFT = _index(UNITS), _index(NUMBERS), _index(WHOLE), _index(SHIFT)
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def _alt(words) -> str:
    return "|".join(sorted(map(re.escape, words), key=len, reverse=True))


_EDGE_L, _EDGE_R = r"(?<![\w\u0900-\u097F.@])", r"(?![\w\u0900-\u097F])"
_AMOUNT = re.compile(
    rf"{_EDGE_L}(?:(?P<shift>{_alt(_SHIFT)})\s+)?"
    rf"(?:(?P<digits>\d[\d,]*(?:\.\d+)?)\s*|(?P<word>{_alt([*_WHOLE, *_NUMBER])})\s+)?"
    rf"(?P<unit>{_alt(_UNIT)}){_EDGE_R}", re.IGNORECASE)


def _plain(text: str) -> str:
    """Same letters however they were typed: ढ़ / ढ + dot / ढ all become ढ; Hindi digits become 0-9."""
    return unicodedata.normalize("NFD", text).replace("\u093c", "").translate(_DIGITS)


def amounts(question: str) -> list[tuple[str, int]]:
    """[(words as written, rupees or count)], in order. A bare "crore" with no number is skipped."""
    out: list[tuple[str, int]] = []
    for m in _AMOUNT.finditer(_plain(question)):
        shift, digits, word = m["shift"], m["digits"], (m["word"] or "").lower()
        if digits:
            n = float(digits.replace(",", ""))
        elif word:
            n = _WHOLE.get(word) or _NUMBER[word]
        elif shift:
            n = 1.0  # "सवा लाख" = 1.25 lakh, "पौने लाख" = 0.75 lakh
        else:
            continue
        if shift:
            n += _SHIFT[shift.lower()]
        item = (m[0].strip(), round(n * _UNIT[m["unit"].lower()]))
        if item not in out:
            out.append(item)
    return out


def prompt_note(question: str) -> str:
    found = amounts(question)
    return "Amounts in the question, already worked out (use exactly these): " \
        + "; ".join(f"{words} = {value}" for words, value in found) if found else ""


def missing_from_sql(question: str, sql: str) -> list[tuple[str, int]]:
    """Amounts the question names that the SQL never uses, written out or as a product (1.5 * 10000000)."""
    wanted = amounts(question)
    if not wanted:
        return []
    tree = parse_one(sql, read="bigquery")
    used = {_number(n) for n in tree.find_all(exp.Literal, exp.Mul)}
    return [(w, v) for w, v in wanted if not any(u is not None and abs(u - v) < 0.5 for u in used)]


def _number(node: exp.Expression) -> float | None:
    if isinstance(node, exp.Paren):
        return _number(node.this)
    if isinstance(node, exp.Mul):
        a, b = _number(node.this), _number(node.expression)
        return None if a is None or b is None else a * b
    if isinstance(node, exp.Literal) and not node.is_string:
        try:
            return float(node.this)
        except ValueError:
            return None
    return None
