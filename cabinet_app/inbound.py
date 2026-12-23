"""Validate signed WhatsApp envelopes before accessing any patient data."""

import logging
import os
import re

log = logging.getLogger("uvicorn.error")


def records(obj, key):
    items = obj.get(key) if isinstance(obj, dict) else None
    return (
        [item for item in items if isinstance(item, dict)]
        if isinstance(items, list)
        else []
    )


def values(payload):
    account = os.getenv("WHATSAPP_BUSINESS_ACCOUNT_ID")
    for entry in records(payload, "entry"):
        if account and entry.get("id") != account:
            log.warning("Cabinet ignored: account mismatch")
            continue
        for change in records(entry, "changes"):
            if change.get("field", "messages") != "messages":
                continue
            value = change.get("value")
            if not isinstance(value, dict):
                continue
            meta = value.get("metadata")
            line = meta.get("phone_number_id") if isinstance(meta, dict) else None
            if isinstance(line, str) and line.isascii() and line.isdigit():
                yield line, value
            else:
                log.warning("Cabinet ignored: invalid line")


def valid_phone(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[1-9][0-9]{7,14}", value))


def valid_id(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 512


def documents(value):
    for msg in records(value, "messages"):
        if msg.get("type") != "document":
            continue
        doc = msg.get("document")
        if (
            not valid_id(msg.get("id"))
            or not isinstance(doc, dict)
            or not valid_id(doc.get("id"))
        ):
            log.warning("Cabinet ignored: malformed document")
            continue
        # A business-scoped ID is not proof of ownership of a registered phone.
        if not valid_phone(msg.get("from")):
            log.warning("Cabinet ignored: unverified sender")
            continue
        yield msg


def receipts(value):
    for status in records(value, "statuses"):
        if (
            valid_phone(status.get("recipient_id"))
            and valid_id(status.get("id"))
            and isinstance(status.get("status"), str)
        ):
            yield status
