"""Which language a caller reads, as far as the interface is concerned.

The rule is the one the interface documents: a `zh*` language tag is Chinese and every
other tag is English. It lives in the domain so a code-keyed catalog and the HTTP
boundary cannot drift into two different decisions about the same request.
"""


def wants_english_language(value: str | None) -> bool:
    """Judge the primary language tag, matching the browser decision. No tag is not English."""
    value = (value or "").strip()
    if not value:
        return False
    primary = value.split(",", 1)[0].split(";", 1)[0].strip().lower()
    return not primary.startswith("zh")
