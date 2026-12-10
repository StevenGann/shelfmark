"""Structured internal part numbers (IPNs).

An IPN is ``DOMAIN-TYPE-NNNNNN``: a 2-4 character domain code, a 2-4 character
type code, and a six-digit sequence allocated per ``(domain, type)`` pair. The
codes carry what discipline the part belongs to and what kind of thing it is;
the sequence carries identity. Everything else stays metadata on the part.

Formatting and validation are pure functions so they can be unit-tested without
touching the database.
"""

from __future__ import annotations

import re

# 2-4 characters, first is a letter, the rest letters or digits.
_CODE_RE = re.compile(r"^[A-Z][A-Z0-9]{1,3}$")
_IPN_RE = re.compile(r"^[A-Z][A-Z0-9]{1,3}-[A-Z][A-Z0-9]{1,3}-[0-9]{6}$")

# The sequence is exactly six digits, 000001-999999.
MIN_SEQ = 1
MAX_SEQ = 999_999

# The seeded vocabulary is a starting point, not a closed enum: a part may carry
# any valid code, and the pairs actually in use are queryable so drift is
# visible rather than forbidden.
DOMAIN_LABELS = {
    "MECH": "Mechanical",
    "ELEC": "Electrical",
    "SFTW": "Software",
    "MFG": "Manufacturing",
    "DOC": "Documentation",
}
TYPE_LABELS = {
    "PRT": "Part",
    "ASM": "Assembly",
    "FIX": "Fixture",
    "TOOL": "Tooling",
    "MAT": "Material",
    "FSTN": "Fastener",
    "PROC": "Procedure",
}

SUGGESTED_DOMAINS = tuple(DOMAIN_LABELS)
SUGGESTED_TYPES = tuple(TYPE_LABELS)


def validate_code(value: str, *, field: str = "code") -> str:
    """Trim and upper-case *value*, then require a valid code shape.

    Returns the normalised code. A value that is not 2-4 characters, does not
    start with a letter, or contains anything but letters and digits raises
    ``ValueError`` naming *field* and the rule; it is never silently
    substituted.
    """
    code = value.strip().upper()
    if not _CODE_RE.fullmatch(code):
        raise ValueError(
            f"{field} must be 2-4 characters, start with a letter, and contain "
            "only letters and digits"
        )
    return code


def format_ipn(domain: str, type_code: str, seq: int) -> str:
    """Return ``DOMAIN-TYPE-NNNNNN`` with the sequence zero-padded to six digits.

    Refuses a sequence of ``0``, anything over ``999999``, or a negative value.
    """
    if seq < MIN_SEQ:
        raise ValueError("IPN sequence must be at least 1")
    if seq > MAX_SEQ:
        raise ValueError("IPN sequence must be at most 999999")
    return f"{domain}-{type_code}-{seq:06d}"


def parse_ipn(ipn: str) -> tuple[str, str, int]:
    """Split a canonical IPN into ``(domain, type_code, seq)``.

    Strict: the input must already be upper-case and match the exact
    ``DOMAIN-TYPE-NNNNNN`` shape. Anything else raises ``ValueError``.
    """
    if not isinstance(ipn, str) or not _IPN_RE.fullmatch(ipn):
        raise ValueError(f"not a valid IPN: {ipn!r}")
    domain, type_code, seq = ipn.split("-")
    return domain, type_code, int(seq)
