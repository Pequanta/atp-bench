"""Literal input for a bounded managed proof task."""

MAX_STATEMENT_BYTES = 8192
TIME_LIMIT = 2000


def statement_text(text):
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Enter a theorem to investigate.")
    if len(text.encode("utf-8")) > MAX_STATEMENT_BYTES:
        raise ValueError("The theorem must fit in 8192 UTF-8 bytes.")
    if any(not c.isprintable() and c not in "\n\t" for c in text):
        raise ValueError("The theorem contains an unsupported control character.")
    return text


def managed_request(text, deadline, *, workspace="reference"):
    # Keep mathematical assumptions and domains in the literal text until
    # formal intake can interpret them. The interface must never invent one.
    return {
        "spec": {
            "theorem": text, "definitions": {}, "assumptions": [], "quantifier_domains": {},
            "allowed_background": [], "targets": [text],
            "verification_policy": {"independent_lean_replay": True},
        },
        "workspace": workspace, "max_cycles": 1, "max_research": 0,
        "timeout_seconds": TIME_LIMIT, "expires_at": deadline,
    }
