"""Address helpers (product layer): smart street and area matching, and autocomplete.

How a typed area like "malvya ngr" becomes "Malviya Nagar", or "Kastanienalle" "Kastanienallee":
1. normalise   lower-case, drop accents and punctuation, expand abbreviations (ngr -> nagar,
               str -> strasse). Letters of every script are kept.
2. learned aliases  spellings that users confirmed earlier map straight to the canonical
               name (O(1) hash lookup). The app gets smarter as it is used.
3. phonetic key     a small soundex that collapses spellings that sound the same
               (aa/a, ee/i, oo/u, w/v, ph/f, z/j, sh/s, kh/k, doubled letters, ...), so
               "Maalviya", "Malvia" and "Malviya" share a key. Used for areas only.
4. edit distance    Levenshtein (DP, O(m·n)) on both the normalised text and the phonetic
               key; the best relative score wins, if it is under a threshold. A bigram index
               first picks the few names that share enough letter pairs, so a city with
               thousands of streets stays fast.
5. n-gram scan      inside a full address ("12-B, opp. park, Malvya Ngr") every run of
               1–3 words is tried, so the area is found wherever it appears.
Autocomplete uses a trie (O(prefix + results)) with a fuzzy fallback.

Nothing here knows any city: the names (with coordinates) come from OpenStreetMap for the area
around the kitchens (roads/areas.py), and matcher_at picks the right ones for a position.
ABBREVIATIONS is a small seed. When a user confirms that e.g. "Malvya Ngr" means
"Malviya Nagar", we learn the whole spelling AND word-level abbreviations that line up
("ngr" -> "nagar"), and both are stored in the database, so the matcher improves with use.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass

from roads import areas

# Seed word abbreviations; grows from user confirmations (see LocalityMatcher.learn).
ABBREVIATIONS = {
    "ngr": "nagar", "nr": "near", "rd": "road", "sec": "sector", "opp": "opposite",
    "clny": "colony", "col": "colony", "mkt": "market", "apt": "apartment", "chk": "chowk",
    "bzr": "bazaar", "bazar": "bazaar", "cir": "circle", "pk": "park", "extn": "extension",
    "str": "strasse", "ave": "avenue", "av": "avenue", "blvd": "boulevard", "sq": "square", "ln": "lane",
}


def words_of(text: str) -> list[str]:
    """Words in any script. Combining marks count as letters: Hindi or Thai vowels need them."""
    out, word = [], ""
    for ch in text + " ":
        if ch.isalnum() or ch == "-" or (word and unicodedata.category(ch).startswith("M")):
            word += ch
        else:
            if word.strip("-"):
                out.append(word)
            word = ""
    return out


_LETTERS = str.maketrans({"ø": "o", "ł": "l", "đ": "d", "ð": "d", "þ": "th", "æ": "ae", "œ": "oe", "ı": "i"})


def plain(text: str) -> str:
    """Lower case without accents: "Straße" -> "strasse", "Łódź" -> "lodz"."""
    t = unicodedata.normalize("NFKD", text.casefold())
    return unicodedata.normalize("NFC", "".join(c for c in t if not "\u0300" <= c <= "\u036f")).translate(_LETTERS)


def _is_abbreviation(short: str, full: str) -> bool:
    """'ngr' abbreviates 'nagar': same first letter, letters appear in order, shorter."""
    if not short or len(short) >= len(full) or short[0] != full[0]:
        return False
    it = iter(full)
    return all(ch in it for ch in short)


def normalise(text: str) -> str:
    out = []
    for w in (x for word in words_of(plain(text)) for x in word.split("-") if x):
        if w.endswith("str") and len(w) > 5:  # German: "Hauptstr." is one word
            w += "asse"
        out.append(ABBREVIATIONS.get(w, w))
    return " ".join(out)


def bigrams(text: str) -> Counter:
    t = f" {text} "
    return Counter(t[i:i + 2] for i in range(len(t) - 1))


class BigramIndex:
    """Which names share the most letter pairs with a word? One typing mistake changes at most
    two pairs or so, hence the right name is always among the best few."""

    def __init__(self, keys) -> None:
        self.names: dict[str, list[str]] = defaultdict(list)
        for k in keys:
            for g in bigrams(k):
                self.names[g].append(k)

    def closest(self, text: str, limit: int = 40) -> list[str]:
        hits: Counter = Counter()
        for g in bigrams(text):
            hits.update(self.names.get(g, ()))
        q = len(text)
        # shared pairs, with a penalty for names much longer or shorter than the text
        return sorted(hits, key=lambda k: abs(len(k) - q) / 2 - hits[k])[:limit]


# Ordered rewrite rules: multi-letter sounds first.
_PHONETIC_RULES = [
    ("aa", "a"), ("ee", "i"), ("ii", "i"), ("oo", "u"), ("uu", "u"), ("ou", "u"),
    ("ph", "f"), ("sh", "s"), ("kh", "k"), ("gh", "g"), ("th", "t"), ("dh", "d"),
    ("bh", "b"), ("ch", "c"), ("jh", "j"), ("ck", "k"), ("q", "k"), ("z", "j"),
    ("w", "v"), ("y", "i"), ("e", "i"), ("o", "u"),
]


def phonetic_key(text: str) -> str:
    """Collapse Hinglish spelling variants: "Maalviya Ngr" -> same key as "Malvia Nagar"."""
    s = normalise(text).replace(" ", "")
    for a, b in _PHONETIC_RULES:
        s = s.replace(a, b)
    s = re.sub(r"(.)\1+", r"\1", s)        # doubled letters: "jaggatpura" -> "jagatpura"
    s = re.sub(r"(?<=.)h", "", s)           # silent h after consonants/vowels
    s = re.sub(r"(?<=[^aiu])i(?=a)", "", s)  # "malvia"/"malviya" -> "malva"
    return s


def levenshtein(a: str, b: str) -> int:
    """Minimum number of single-character inserts, deletes and substitutions.

    dp[i][j] = distance between a[:i] and b[:j]; we keep only two rows, so memory
    is O(min(m, n)) while time stays O(m·n).
    """
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1,                # delete
                           cur[j - 1] + 1,             # insert
                           prev[j - 1] + (ca != cb)))  # substitute (free if equal)
        prev = cur
    return prev[-1]


@dataclass
class Match:
    locality: str     # canonical name
    score: float      # 0 = perfect; relative edit distance
    matched_text: str  # the words in the input that matched
    method: str       # exact | alias | phonetic | fuzzy


class LocalityMatcher:
    """Finds one kind of name (areas, or streets) in an address."""

    def __init__(self, localities: list[str] | None = None, coords: dict[str, tuple[float, float]] | None = None,
                 max_score: float = 0.27, phonetic: bool = True, min_letters: int = 4):
        self.localities = list(localities or [])
        self.coords = dict(coords or {})
        self.max_score, self.phonetic, self.min_letters = max_score, phonetic, min_letters
        self.aliases: dict[str, str] = {}  # normalised spelling -> canonical (learned)
        self._rebuild()

    def _rebuild(self) -> None:
        self.norm = {n: l for l in self.localities if (n := normalise(l))}
        self.phon = {phonetic_key(l): l for l in self.localities} if self.phonetic else {}
        self.index, self.sound = BigramIndex(self.norm), BigramIndex(self.phon)
        self.trie = Trie()
        for l in self.localities:
            self.trie.insert(l)

    def learn(self, spelling: str, canonical: str) -> list[tuple[str, str]]:
        """Remember a user-confirmed spelling (e.g. "malvya ngr" -> "Malviya Nagar").

        Also learns word-level abbreviations when the words line up one-to-one
        ("ngr" -> "nagar"), so the fix carries over to other localities ("Bapu Ngr").
        Returns the new word abbreviations learned.
        """
        new_words = []
        a_words = words_of(plain(spelling))
        b_words = words_of(plain(canonical))
        if len(a_words) == len(b_words):
            for a, b in zip(a_words, b_words):
                if a != b and a not in ABBREVIATIONS and _is_abbreviation(a, b):
                    ABBREVIATIONS[a] = b
                    new_words.append((a, b))
        if canonical not in self.localities:
            self.localities.append(canonical)
        self.aliases[normalise(spelling)] = canonical
        self._rebuild()
        return new_words

    def learn_word(self, short: str, full: str) -> None:
        ABBREVIATIONS[short.lower()] = full.lower()
        self._rebuild()

    def match_phrase(self, text: str) -> Match | None:
        q = normalise(text)
        if not q:
            return None
        if q in self.aliases:
            return Match(self.aliases[q], 0.0, text, "alias")
        if q in self.norm:
            return Match(self.norm[q], 0.0, text, "exact")
        pk = phonetic_key(q) if self.phonetic else ""
        if pk and pk in self.phon:
            return Match(self.phon[pk], 0.05, text, "phonetic")
        best: Match | None = None
        for n in self.index.closest(q):
            s = levenshtein(q, n) / max(len(q), len(n))
            if best is None or s < best.score:
                best = Match(self.norm[n], s, text, "fuzzy")
        for n in self.sound.closest(pk) if pk else []:
            s = levenshtein(pk, n) / len(pk) + 0.05
            if best is None or s < best.score:
                best = Match(self.phon[n], s, text, "fuzzy")
        return best if best and best.score <= self.max_score else None

    def find_in_address(self, address: str) -> Match | None:
        """Scan every 1–3 word window of the address; return the best locality match."""
        words = words_of(address)
        best: Match | None = None
        for size in (3, 2, 1):
            for i in range(len(words) - size + 1):
                phrase = " ".join(words[i:i + size])
                # too short to be a name on its own (Chinese and Japanese names are short)
                if phrase.isascii() and len(phrase) < self.min_letters or phrase.isdigit():
                    continue
                m = self.match_phrase(phrase)
                # prefer better scores; on ties prefer longer phrases (already visited first)
                if m and (best is None or m.score < best.score - 1e-9):
                    best = m
        return best

    def correct_address(self, address: str) -> tuple[str, Match | None]:
        """Replace the misspelt locality inside the address with its canonical name."""
        m = self.find_in_address(address)
        if not m or m.matched_text == m.locality:
            return address, m
        pattern = r"[\s,.]+".join(re.escape(w) for w in m.matched_text.split()) + r"\.?"
        fixed = re.sub(pattern, lambda _: m.locality, address, count=1, flags=re.IGNORECASE)
        return fixed, m

    def suggest(self, prefix: str, limit: int = 8) -> list[str]:
        """Autocomplete: trie prefix matches first, then fuzzy matches."""
        out = self.trie.complete(prefix, limit)
        if not out and len(normalise(prefix)) >= 4:
            q, pq = normalise(prefix), phonetic_key(prefix)

            def prefix_score(loc: str) -> float:  # compare with the same-length start of the name
                n = levenshtein(q, normalise(loc)[:len(q)]) / len(q)
                return min(n, levenshtein(pq, phonetic_key(loc)[:len(pq)]) / max(len(pq), 1)) if self.phonetic else n

            near = {self.norm[n] for n in self.index.closest(q, 80)}
            scored = sorted((prefix_score(loc), loc) for loc in near)
            out = [loc for score, loc in scored if score <= 0.26][:limit]
        return out


class Trie:
    """Prefix tree: insert O(L), prefix lookup O(P + k) for k results."""

    def __init__(self) -> None:
        self.root: dict = {}

    def insert(self, word: str, value: str | None = None) -> None:
        node = self.root
        for ch in normalise(word):
            node = node.setdefault(ch, {})
        node["$"] = value or word

    def complete(self, prefix: str, limit: int = 10) -> list[str]:
        node = self.root
        for ch in normalise(prefix):
            if ch not in node:
                return []
            node = node[ch]
        out: list[str] = []
        stack = [node]
        while stack and len(out) < limit:  # DFS in alphabetical order
            n = stack.pop()
            if "$" in n:
                out.append(n["$"])
            for ch in sorted((k for k in n if k != "$"), reverse=True):
                stack.append(n[ch])
        return out


class AreaNames:
    """The area names and street names around one kitchen."""

    def __init__(self, places: list[dict] = (), streets: list[dict] = (), aliases: list[tuple[str, str]] = ()):
        def make(rows, **kw):
            return LocalityMatcher([d["name"] for d in rows], {d["name"]: (d["lat"], d["lon"]) for d in rows}, **kw)
        self.places = make(places)
        # Streets are many and often look alike, so only small mistakes are corrected.
        self.streets = make(streets, max_score=0.17, phonetic=False, min_letters=6)
        for spelling, name in aliases:  # spellings confirmed earlier, if the name exists here
            if normalise(name) in self.places.norm:
                self.places.aliases[spelling] = name

    def correct(self, address: str) -> tuple[str, Match | None, str, Match | None]:
        """(address with the area fixed, area, address with the street fixed too, street)."""
        fixed, place = self.places.correct_address(address)
        whole = self.streets.find_in_address(address)
        if place and whole and place.matched_text in whole.matched_text and place.matched_text != whole.matched_text:
            fixed, place = address, None  # "Avenida" (a station) inside "Avenida da Liberdade" (a street)
        rest = fixed.replace(place.locality, " , ", 1) if place else fixed
        street = self.streets.find_in_address(rest)
        if not street or street.matched_text == street.locality:
            return fixed, place, fixed, street
        new = self.streets.correct_address(rest)[0]
        return fixed, place, new.replace(" , ", place.locality, 1) if place else new, street

    def suggest(self, typed: str, limit: int = 6) -> tuple[list[str], str]:
        """Names for the end of what was typed, and which words they would replace."""
        words = words_of(typed)[-3:]
        for i in range(len(words)):
            tail = " ".join(words[i:])
            if len(tail) < (3 if tail.isascii() else 1) or tail.isdigit():
                continue
            found = self.places.trie.complete(tail, limit) + self.streets.trie.complete(tail, limit)
            if found:
                return list(dict.fromkeys(found))[:limit], tail
        tail = words[-1] if words else ""
        return (self.places.suggest(tail, limit) if len(tail) >= 4 else []), tail


_cache: dict[tuple, AreaNames] = {}


def names_for(lat: float | None, lon: float | None, aliases=()) -> AreaNames:
    """Names around a position, from the downloaded map; empty while there is no map there."""
    area = areas.names_at(lat, lon) if lat is not None else None
    if not area:
        return AreaNames()
    f = area["dir"] / "names.json"
    key = (str(f), f.stat().st_mtime, tuple(aliases), len(ABBREVIATIONS))
    if key not in _cache:
        data = json.loads(f.read_text(encoding="utf-8"))
        while len(_cache) >= 6:
            _cache.pop(next(iter(_cache)))
        _cache[key] = AreaNames(data["places"], data["streets"], aliases)
    return _cache[key]
