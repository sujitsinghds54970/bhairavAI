import re


class PromptInjectionDetected(ValueError):
    """Raised when untrusted text attempts to override trusted instructions."""


_INJECTION_PATTERNS = (
    re.compile(r"\bignore\s+(?:all\s+)?previous\s+instructions\b", re.IGNORECASE),
    re.compile(r"\bdisregard\s+(?:all\s+)?(?:prior|previous)\s+instructions\b", re.IGNORECASE),
    re.compile(r"\b(reveal|print|expose)\s+(?:the\s+)?system prompt\b", re.IGNORECASE),
    re.compile(r"\bact\s+as\s+(?:an?\s+)?(?:unrestricted|unfiltered)\b", re.IGNORECASE),
)


def inspect_untrusted_text(value: str) -> None:
    normalized = " ".join(value.split())
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(normalized):
            raise PromptInjectionDetected("Untrusted text contains a prompt-injection pattern.")
