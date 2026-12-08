"""Name parsing and compatibility.

"Compatible" (handoff section 7): same last name, and first names equal, a known nickname,
or a matching initial. Compatible is never enough to merge; it only makes two records
candidates for review.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

TITLES = {"dr", "prof", "professor", "mr", "mrs", "ms", "mx", "sir"}
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "phd", "md", "mba", "esq", "pe"}
PARTICLES = {"van", "von", "de", "der", "den", "da", "das", "do", "dos", "del", "della", "di", "du", "la", "le", "bin", "ibn", "al", "el", "st"}

_NICK_GROUPS = [
    "robert rob bob bobby robbie bert",
    "william will bill billy liam",
    "elizabeth liz beth betsy eliza lisa libby",
    "james jim jimmy jamie",
    "michael mike mikey mick",
    "katherine catherine kathryn kate katie cathy kathy kat",
    "richard rick rich dick ricky",
    "thomas tom tommy",
    "joseph joe joey",
    "daniel dan danny",
    "david dave davey",
    "christopher chris kit",
    "christina christine chris tina",
    "matthew matt",
    "jennifer jen jenny",
    "margaret maggie meg peggy greta",
    "alexander alex sasha xander",
    "alexandra alex sasha lexi",
    "samuel sam sammy",
    "samantha sam sammie",
    "benjamin ben benny",
    "nicholas nick nicky",
    "anthony tony",
    "andrew andy drew",
    "jonathan jon jonny",
    "steven stephen steve",
    "edward ed eddie ted ned",
    "patricia pat patty trish",
    "patrick pat paddy",
    "susan sue susie",
    "deborah debra deb debbie",
    "rebecca becky becca",
    "victoria vicky tori",
    "zachary zach zack",
    "joshua josh",
    "timothy tim timmy",
    "kenneth ken kenny",
    "ronald ron ronnie",
    "donald don donnie",
    "gregory greg",
    "jeffrey geoffrey jeff geoff",
    "lawrence laurence larry",
    "charles charlie chuck chas",
    "peter pete",
    "philip phillip phil",
    "raymond ray",
    "theodore ted teddy theo",
    "frederick fred freddie",
    "albert al bert",
    "hiroshi hiro",
    "tomas tom",
    "eleanor elena ellie nora",
    "abigail abby",
    "olivia liv",
    "jacqueline jackie",
    "nathaniel nathan nate",
    "gabriel gabe",
    "gabriella gabriela gabby",
    "isabel isabella izzy bella",
    "mohammed mohammad muhammad mohamed",
]
NICKNAMES: dict[str, set[int]] = {}
for _i, _g in enumerate(_NICK_GROUPS):
    for _n in _g.split():
        NICKNAMES.setdefault(_n, set()).add(_i)


def fold(text: str) -> str:
    """Lowercase, strip accents, keep letters, digits, spaces and hyphens."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"[^a-z0-9\s\-,]", " ", text.replace(".", ". "))
    return re.sub(r"\s+", " ", text).strip()


@dataclass(frozen=True)
class ParsedName:
    first: str
    middles: tuple[str, ...]
    last: str

    @property
    def last_key(self) -> str:
        return self.last.replace(" ", "").replace("-", "")

    @property
    def last_parts(self) -> set[str]:
        return {p for p in re.split(r"[\s\-]", self.last) if p and p not in PARTICLES}

    @property
    def key(self) -> str:
        """A normalized full-name string, used for hashing and grouping."""
        return " ".join([self.first, *self.middles, self.last]).strip()


def parse_name(raw: str) -> ParsedName:
    folded = fold(raw)
    if "," in folded:  # "Last, First M."
        last_part, _, rest = folded.partition(",")
        tokens = rest.replace(",", " ").split() + last_part.split()
        lead = len(rest.replace(",", " ").split())
    else:
        tokens = folded.split()
        lead = None
    tokens = [t for t in tokens if t not in TITLES and t not in SUFFIXES]
    if not tokens:
        return ParsedName("", (), "")
    if len(tokens) == 1:
        return ParsedName("", (), tokens[0])
    if lead is not None and 0 < lead < len(tokens):
        given, family = tokens[:lead], tokens[lead:]
    else:
        # attach particles ("van der Berg") to the last name
        cut = len(tokens) - 1
        while cut > 1 and tokens[cut - 1] in PARTICLES:
            cut -= 1
        given, family = tokens[:cut], tokens[cut:]
    first = given[0]
    middles = tuple(t[0] for t in given[1:])
    return ParsedName(first, middles, " ".join(family))


def _first_compatible(a: str, b: str) -> tuple[bool, str]:
    if not a or not b:
        return True, "first name missing"
    if a == b:
        return True, "same first name"
    if len(a) == 1 or len(b) == 1:
        return (True, "matching initial") if a[0] == b[0] else (False, "different initials")
    if NICKNAMES.get(a, set()) & NICKNAMES.get(b, set()):
        return True, "known nickname"
    return False, "different first names"


def compatible(x: str | ParsedName, y: str | ParsedName) -> tuple[bool, str]:
    """Could these two names belong to the same person? Returns (answer, reason)."""
    a = x if isinstance(x, ParsedName) else parse_name(x)
    b = y if isinstance(y, ParsedName) else parse_name(y)
    if not a.last or not b.last:
        return False, "missing last name"
    if a.last_key != b.last_key:
        if not (a.last_parts & b.last_parts) or not ("-" in a.last or "-" in b.last or " " in a.last or " " in b.last):
            return False, "different last names"
        last_reason = "shared part of a compound last name"
    else:
        last_reason = "same last name"
    ok, why = _first_compatible(a.first, b.first)
    if not ok:
        return False, why
    if a.middles and b.middles and a.middles[0] != b.middles[0]:
        return False, "different middle initials"
    return True, f"{last_reason}, {why}"


def exact(x: str, y: str) -> bool:
    a, b = parse_name(x), parse_name(y)
    return bool(a.last) and a.first == b.first and a.last_key == b.last_key and (
        not a.middles or not b.middles or a.middles == b.middles
    )


def org_key(name: str) -> str:
    """Normalize organisation names for comparison: drop legal suffixes and punctuation."""
    s = fold(name).replace(",", " ")
    s = re.sub(r"\b(inc|incorporated|llc|l l c|ltd|limited|corp|corporation|co|company|plc|gmbh|sa|lp|llp|the)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()
