"""Match a written place name to a settlement in the directory.

The feed a caller reads rarely spells a place the way Nova Poshta does. Four
kinds of mismatch turn up, and each needs a different rule:

    Volchansk   Russian-derived Latin; the directory ships Vovchansk
    Pechenih    a truncated stem of Pechenihy
    Pechenegs   an English plural, from a translation that turned the town
                Печеніги into the medieval Pechenegs

Grammatical case is NOT handled here. "Дергачей" and "Печенігів" are genitive
plurals, and recovering a nominative needs language rules rather than string
rules. A caller that reads inflected prose should strip the case first.

Every rule here is deterministic. There is no edit-distance matching, on
purpose. An earlier experiment at a 0.86 similarity cutoff produced
poltava -> Полтавка, sumy -> Сумці, and chernihiv -> Черняхів. Roughly half
its rescues were wrong, and wrong about oblast capitals.
"""

import bisect
import collections
import re

# Cyrillic to Latin, close to how a feed writes a Russian name. The directory
# transliterates from Ukrainian, so "Вовчанськ" ships as "Vovchansk" while a
# feed writes "Volchansk". Index our own transliteration of both Cyrillic
# names and neither side needs fuzzy matching.
CYRILLIC_TO_LATIN = {
    "а": "a", "б": "b", "в": "v", "г": "h", "ґ": "g", "д": "d", "е": "e",
    "ё": "e", "є": "ie", "ж": "zh", "з": "z", "и": "y", "і": "i", "ї": "i",
    "й": "i", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p",
    "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e",
    "ю": "iu", "я": "ia", " ": " ", "-": " ", "'": "", "’": "",
}

# Pairs that collapse the differences between romanization schemes.
# "Balakliya" and "Balakliia" fold to the same key, as do "Dergachi" and
# "Derhachi".
FOLD_RULES = (
    ("shch", "sc"), ("zh", "j"), ("kh", "h"), ("ch", "c"), ("sh", "s"),
    ("ts", "c"), ("yi", "i"), ("iy", "i"), ("yy", "i"), ("ii", "i"),
    ("ye", "e"), ("ya", "a"), ("yu", "u"), ("ie", "e"), ("ia", "a"),
    ("iu", "u"), ("y", "i"), ("g", "h"), ("'", ""), ("’", ""), ("-", " "),
)

# A prefix shorter than this matches far too much. Measured across the
# directory: a 5-character prefix is ambiguous for 66% of keys, and even
# 8 characters for 23%. The prefix tier also demands a unique answer.
MIN_PREFIX_LENGTH = 6

# How the match was found, best first. A match through our own
# transliteration of Description outranks one through the shipped
# DescriptionTranslit, because Nova Poshta ships some wrong Latin names:
# Бражники, Горбані, and Заїки all carry DescriptionTranslit "Kharkiv".
SOURCE_RANK = {"name": 0, "name_ru": 1, "name_latin": 2}

# Settlement type, best first. Names collide hard, and the bigger place is
# almost always the one a writer means. Without this, "Poltava" answers with
# a village of that name in Luhansk oblast ahead of the oblast capital.
TYPE_RANK = {"місто": 0, "селище міського типу": 1, "селище": 2, "село": 3}

# Tiers, best first.
EXACT = "exact"
PLURAL = "plural"
PREFIX = "unique-prefix"

_REPEATED = re.compile(r"(.)\1+")
_WHITESPACE = re.compile(r"\s+")
_QUALIFIER = re.compile(r"\s*\(.*$")


def to_latin(text):
    """Transliterate Cyrillic to Latin, letter by letter."""
    return "".join(CYRILLIC_TO_LATIN.get(ch, ch) for ch in (text or "").lower())


def fold(text):
    """Reduce a name to a key that ignores romanization differences."""
    text = (text or "").lower()
    for old, new in FOLD_RULES:
        text = text.replace(old, new)
    text = _REPEATED.sub(r"\1", text)
    return _WHITESPACE.sub(" ", text).strip()


def fold_any(text):
    """Fold a name written in either alphabet."""
    return fold(to_latin(text))


class SettlementMatcher:
    """A name index over the joined settlement view.

    Build it once. A lookup costs a dict hit, or a short binary search for
    the prefix tier.
    """

    def __init__(self, records):
        self.records = list(records)
        self._exact = collections.defaultdict(list)
        for record in self.records:
            for field in ("name", "name_ru", "name_latin"):
                value = _QUALIFIER.sub("", record.get(field) or "").strip()
                if not value:
                    continue
                key = fold_any(value)
                if key:
                    self._exact[key].append((SOURCE_RANK[field], record))
        self._keys = sorted(self._exact)

    # -- lookup ---------------------------------------------------------

    def match(self, name, oblast=None, tiers=(EXACT, PLURAL, PREFIX)):
        """Return (records, tier). Records are best first, empty on no match.

        The tiers run in order and the first that answers wins. Pass a
        shorter `tiers` tuple to refuse the looser rules.
        """
        key = fold_any(name)
        if not key:
            return [], None

        if EXACT in tiers:
            found = self._lookup(key, oblast)
            if found:
                return found, EXACT

        # An English plural, from a translated feed. Measured across all
        # 25,221 folded keys, stripping a trailing -s lands on a different
        # place zero times, so this rule costs nothing.
        if PLURAL in tiers and key.endswith("s") and len(key) > MIN_PREFIX_LENGTH:
            found = self._lookup(key[:-1], oblast)
            if found:
                return found, PLURAL

        if PREFIX in tiers:
            for probe in self._prefix_probes(key):
                found = self._unique_prefix(probe, oblast)
                if found:
                    return found, PREFIX

        return [], None

    def match_one(self, name, oblast=None, tiers=(EXACT, PLURAL, PREFIX)):
        """Return the single best record, or None."""
        found, _tier = self.match(name, oblast=oblast, tiers=tiers)
        return found[0] if found else None

    # -- internals ------------------------------------------------------

    def _prefix_probes(self, key):
        """The keys the prefix tier will try, longest first."""
        probes = []
        if len(key) >= MIN_PREFIX_LENGTH:
            probes.append(key)
            if key.endswith("s"):
                probes.append(key[:-1])
        return probes

    def _lookup(self, key, oblast):
        return self._rank(self._exact.get(key, ()), oblast)

    def _unique_prefix(self, probe, oblast):
        """Accept a prefix only when it names exactly one place.

        "Pechen" hits Печеніги, Печеніжин, and Печенія, so it answers
        nothing. "Pechenih" hits only Печеніги.
        """
        if len(probe) < MIN_PREFIX_LENGTH:
            return []
        entries = []
        index = bisect.bisect_left(self._keys, probe)
        while index < len(self._keys) and self._keys[index].startswith(probe):
            entries.extend(self._exact[self._keys[index]])
            index += 1
        if len({id(record) for _rank, record in entries}) == 0:
            return []
        distinct = {record["ref"] for _rank, record in entries}
        if len(distinct) != 1:
            return []
        return self._rank(entries, oblast)

    def _rank(self, entries, oblast):
        """Order candidates and drop duplicates.

        An oblast the caller named wins first. Then the field the match came
        through, so a real name beats a mislabelled DescriptionTranslit.
        """
        seen = set()
        ranked = []
        for source_rank, record in entries:
            if record["ref"] in seen:
                continue
            seen.add(record["ref"])
            in_oblast = 0 if (oblast and record.get("oblast") == oblast) else 1
            type_rank = TYPE_RANK.get(record.get("type"), 9)
            ranked.append((in_oblast, type_rank, source_rank,
                           record.get("name") or "", record))
        ranked.sort(key=lambda item: item[:4])
        if oblast:
            preferred = [item for item in ranked if item[0] == 0]
            if preferred:
                ranked = preferred
        return [item[4] for item in ranked]
