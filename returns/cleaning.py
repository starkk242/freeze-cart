"""Rules for one historical order. The importer and the prediction API share them."""

import re

from config.errors import DomainError
from config.timeparse import parse_utc

PRICES = {"lamp": 8000, "stool": 12000}
EXTRA_PRICE = 2500
CHANNELS = {"web", "app", "store"}
RETURNED = {"0": False, "1": True, "false": False, "true": True, "no": False, "yes": True}
EMAIL = re.compile(r"[^@\s\0]+@[^@\s\0]+")
MAX_EMAIL = 254  # RFC 5321; an unbounded value would not fit in the index


def clean_email(raw):
    email = raw.strip().lower()
    if len(email) > MAX_EMAIL or not EMAIL.fullmatch(email):
        raise DomainError("invalid_email")
    return email


def clean_sku(raw):
    sku = raw.strip().lower()
    if sku not in PRICES:
        raise DomainError("unknown_sku")
    return sku


def clean_extra(raw, sku):
    extra = raw.strip().lower() or None
    if extra and (extra, sku) != ("cushion", "stool"):
        raise DomainError("extra_not_allowed")
    return extra


def clean_total(raw, sku, extra):
    total = PRICES[sku] + (EXTRA_PRICE if extra else 0)
    if raw != str(total):
        raise DomainError("bad_total")
    return total


def clean_date(raw):
    try:
        return parse_utc(raw)
    except ValueError:
        raise DomainError("bad_date") from None


def clean_returned(raw):
    try:
        return RETURNED[raw.lower()]
    except KeyError:
        raise DomainError("bad_returned") from None


def clean_channel(raw):
    channel = raw.lower()
    if channel not in CHANNELS:
        raise DomainError("bad_channel")
    return channel


def clean_row(row):
    """CSV fields -> values in the same order. The first failed check raises."""
    order_id, email, sku, extra, channel, created_at, total, returned = row
    email = clean_email(email)
    sku = clean_sku(sku)
    extra = clean_extra(extra, sku)
    total = clean_total(total, sku, extra)
    created_at = clean_date(created_at)
    returned = clean_returned(returned)
    channel = clean_channel(channel)
    return order_id, email, sku, extra, channel, created_at, total, returned
