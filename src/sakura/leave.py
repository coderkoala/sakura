"""Leaving a mailing list, after the owner said yes to this one.

A mail names the way in `List-Unsubscribe`. With `List-Unsubscribe-Post` (RFC 8058) one request to that address is enough. Else a mail does
it, which waits in the outbox, or a page, which the owner opens. The sender learns that the address is read; that is why each one is asked.
"""

import re
from email import policy as email_policy
from email.parser import BytesHeaderParser
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlsplit

from .mail import MailError
from .webpage import WebError, post, site_of

SUSPECT = "spam"


def way_out(app: Any, sender: str) -> dict[str, Any]:
    """How the newest mail of that sender says one can leave. Asks nobody."""
    mails = [each for each in app.mail.export_data() if each["from_email"].lower() == sender.strip().lower()]
    if not mails:
        raise MailError(f"there is no mail from {sender}")
    if any(each["mailbox"] == SUSPECT for each in mails):
        raise MailError(f"mail from {sender} is marked as spam. An answer would tell them that your address is read, so I do not send one")
    newest = max(mails, key=lambda each: each["received_at"])
    source = Path(newest.get("source") or "")
    if not source.is_absolute() or not source.is_file():
        raise MailError("the file of that mail is not on this computer, and only its text is kept")
    with source.open("rb") as handle:
        head = BytesHeaderParser(policy=email_policy.compat32).parsebytes(handle.read(500_000))
    if (known := str(head.get("Message-ID", "") or "").strip().strip("<>")) and known != newest["message_id"].strip("<>"):
        raise MailError(f"{source} holds another mail now")
    ways = re.findall(r"<\s*([^>]+?)\s*>", re.sub(r"\s+", "", str(head.get("List-Unsubscribe", "") or "")))
    web = next((each for each in ways if each.lower().startswith("https://")), None)
    mail = next((each for each in ways if each.lower().startswith("mailto:")), None)
    out = {"from": newest["from_email"], "mail": newest["id"], "subject": newest["subject"], "ids": [each["id"] for each in mails if each["unread"]]}
    if web and re.sub(r"\s", "", str(head.get("List-Unsubscribe-Post", "") or "")).lower() == "list-unsubscribe=one-click":
        return {**out, "how": "post", "address": web, "site": site_of(web)}
    if mail:
        parts = urlsplit(mail)
        to, asked = unquote(parts.path), parse_qs(parts.query)
        if re.fullmatch(r"[^\s@,;<>]{1,200}@[\w.-]{3,200}", to):
            return {**out, "how": "mail", "to": to, "about": asked.get("subject", ["unsubscribe"])[0][:200], "body": asked.get("body", ["unsubscribe"])[0][:1000]}
    if web:
        return {**out, "how": "page", "address": web, "site": site_of(web)}
    raise MailError(f"{out['from']} names no way that I can use. There may be a link at the end of mail #{newest['id']}")


def said(way: dict[str, Any]) -> str:
    """What would happen, before it does."""
    return {"post": f"One request to {way.get('site')} takes you off the list of {way['from']}. They learn that your address is read.",
            "mail": f"A mail to {way.get('to')} takes you off the list of {way['from']}. I put it into the outbox; you send it.",
            "page": f"{way['from']} wants you to open a page: {way.get('address')}"}[way["how"]]


def leave(app: Any, way: dict[str, Any], send: Callable[..., tuple[int, bytes]] = post) -> str:
    if way["how"] == "page":
        return said(way)
    if way["how"] == "mail":
        draft = app.drafts.add(to=[way["to"]], subject=" ".join(way["about"].split()), body=way["body"])
        return f"Draft #{draft['id']} waits in the outbox."
    status, _answer = send(way["address"], b"List-Unsubscribe=One-Click", "application/x-www-form-urlencoded")
    if not 200 <= status < 300:
        raise WebError(f"{way['site']} answered with {status}, so you may still be on the list. The page is: {way['address']}")
    for number in way["ids"]:
        app.mail.mark_read(number)
    return f"{way['site']} took it. If mail from {way['from']} still comes after ten days, treat it as spam."
