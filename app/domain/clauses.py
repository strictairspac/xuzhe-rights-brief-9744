from dataclasses import dataclass
import re
from unicodedata import normalize


ID = re.compile(r"DOC-[A-Z]{3,12}")
LOCATOR = re.compile(r"[A-Z0-9][A-Z0-9.:-]{0,20}")
CLASSES = {"viewer", "editor", "publisher"}
EFFECT_ORDER = {"allow": 0, "reserve": 1, "deny": 2}


def compact(value):
    if not isinstance(value, str) or len(value) > 200:
        raise ValueError("work identifier must be a short title")
    return " ".join(re.findall(r"[^\W_]+", normalize("NFKC", value).casefold()))


def short_text(value, field, maxlen):
    if not isinstance(value, str) or not value.strip() or len(value) > maxlen:
        raise ValueError(f"invalid {field}")
    return value.strip()


def day(value):
    if type(value) is not int or not 0 <= value <= 100_000:
        raise ValueError("day must be a nonnegative number on the contract calendar")
    return value


def revision(value):
    if type(value) is not int or not 1 <= value <= 1_000_000:
        raise ValueError("invalid clause release revision")
    return value


def access_list(value, name):
    if not isinstance(value, list) or not value or any(type(role) is not str or role not in CLASSES for role in value):
        raise ValueError(f"invalid {name} binding")
    return frozenset(value)


def criterion(value, choices, name, *, wildcard=False):
    if not isinstance(value, str) or (value not in choices and not (wildcard and value == "*")):
        raise ValueError(f"unknown {name}")
    return value


@dataclass(frozen=True)
class Scope:
    territory: str
    language: str
    medium: str
    from_day: int
    until_day: int

    def specificity(self, territory, language, medium, examined):
        expected = (self.territory, self.language, self.medium)
        actual = (territory, language, medium)
        if not self.from_day <= examined < self.until_day:
            return None
        if any(want != got and want not in {"*", "WORLD"} for want, got in zip(expected, actual)):
            return None
        return tuple(int(want == got) for want, got in zip(expected, actual))


@dataclass(frozen=True)
class Clause:
    key: str
    locator: str
    scope: Scope
    effect: str
    reason: str
    excerpt: str
    summary_roles: frozenset[str]
    quote_roles: frozenset[str]

    @classmethod
    def parse(cls, row, document, policy):
        if row.get("contract") != document["id"] or revision(row.get("version")) != document["revision"]:
            raise ValueError("clause version is not linked to the active contract")
        locator = row.get("locator")
        if not isinstance(locator, str) or not LOCATOR.fullmatch(locator):
            raise ValueError("invalid clause page or section")
        effect = criterion(row.get("effect"), EFFECT_ORDER, "clause effect")
        language = criterion(row.get("language"), policy["languages"], "clause language", wildcard=True)
        territory = criterion(row.get("territory"), [*policy["countries"], "WORLD"], "clause territory")
        medium = criterion(row.get("format"), policy["formats"].values(), "clause medium", wildcard=True)
        start, end = day(row.get("from_day")), day(row.get("until_day"))
        if start >= end:
            raise ValueError("invalid notice duration")
        summary = access_list(row.get("summary_roles"), "summary")
        quote = access_list(row.get("quote_roles"), "quote")
        if not quote <= summary:
            raise ValueError("quote roles must also see the applicability summary")
        reason = short_text(row.get("public_reason"), "summary text", 260)
        excerpt = short_text(row.get("excerpt"), "quote text", 800)
        scope = Scope(territory, language, medium, start, end)
        return cls(row["id"], locator, scope, effect, reason, excerpt, summary, quote)

    def evidence(self, role, document):
        return {"id": self.key, "section": self.locator, "contract": document["id"], "revision": document["revision"],
                "effect": self.effect, "summary": self.reason, "quote": self.excerpt if role in self.quote_roles else None,
                "quote_status": "shown" if role in self.quote_roles else "restricted",
                "validity": [self.scope.from_day, self.scope.until_day], "territory": self.scope.territory}
