"""Web pages kept as text on this computer, to read later and without a connection.

A page is fetched only by the owner's own command. Its text is somebody else's: it is shown and searched, and never followed.
"""

import re
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .privacy import ensure_private_dir, write_private_text
from .records import RecordError
from .verify import VerificationResult
from .webpage import WebError, read_page

MOST = 400_000  # characters of one page


def folder(records: Any) -> Path:
    return Path(records.db.path).parent / "pages"


def _patiently(address: str) -> Any:
    return read_page(address, timeout_s=20.0)  # the owner waits for this one page


def save(records: Any, address: str, read: Any = _patiently) -> dict[str, Any]:
    """Keep the text of a page and put it into the reading queue. A page that is there already is fetched anew."""
    page = read(address)
    text = "\n\n".join(page.blocks).strip()
    if len(text) < 200:
        raise WebError("there is hardly any text on that page. It may need a browser or an account")
    link, title = page.asked or address, " ".join((page.title or page.url).split())[:180]
    old = next((each for each in records.list("reading", closed=True) if each["fields"].get("link") == link), None)
    if old is None:
        taken = {each["title"].lower() for each in records.list("reading")}
        name, number = title, 2
        while name.lower() in taken:
            name, number = f"{title} ({number})", number + 1
        old = records.add("reading", name, fields={"link": link})
    head = f"{title}\n{page.url}\nKept {page.at[:10]}" + "".join(f", {name} {day}" for name, day in page.dates.items())
    ensure_private_dir(folder(records))
    write_private_text(folder(records) / f"{old['id']}.txt", f"{head}\n\n{text[:MOST]}\n")
    return {"id": old["id"], "title": old["title"], "words": len(text.split()), "cut": len(text) > MOST}


def text_of(records: Any, what: str) -> str:
    item = records.get(int(what)) if str(what).isdigit() else records.find(what)
    path = folder(records) / f"{item['id']}.txt"
    if item["kind"] != "reading" or not path.is_file():
        raise RecordError(f"the text of #{item['id']} {item['title']} is not kept here. To keep it: sakura pages save ADDRESS")
    return path.read_text(encoding="utf-8")


def find(records: Any, words: str) -> list[dict[str, Any]]:
    """Kept pages with all these words, and the first passage that has one of them."""
    wanted, out = re.findall(r"\w+", words.lower()), []
    if not wanted:
        raise RecordError("say what to look for")
    known = {each["id"]: each for each in records.list("reading", closed=True)}
    for path in sorted(folder(records).glob("*.txt"), key=lambda each: each.name) if folder(records).is_dir() else []:
        item = known.get(int(path.stem)) if path.stem.isdigit() else None
        if item is None:
            continue
        text = path.read_text(encoding="utf-8")
        if all(re.search(rf"(?<!\w){re.escape(word)}", text.lower()) for word in wanted):
            parts = text.split("\n\n")[1:] or [text]
            best = max(parts, key=lambda part: sum(word in part.lower() for word in wanted))
            at = max(0, min((spot for word in wanted if (spot := best.lower().find(word)) >= 0), default=0) - 80)
            out.append({"id": item["id"], "title": item["title"], "link": item["fields"].get("link", ""), "text": " ".join(best[at:at + 300].split())})
    return out[:20]


def forget(records: Any) -> int:
    """Delete the texts of pages whose record is gone. `records` is anything with the database as `db`."""
    known, gone = {row[0] for row in records.db.conn.execute("SELECT id FROM records WHERE kind = 'reading'")}, 0
    for path in folder(records).glob("*.txt") if folder(records).is_dir() else []:
        if path.stem.isdigit() and int(path.stem) not in known:
            path.unlink()
            gone += 1
    return gone


def page_capabilities() -> list[Capability]:
    def run(ctx: CapabilityContext, given: dict[str, Any]) -> dict[str, Any]:
        if ctx.records is None:
            raise CapabilityError("your local records are not available here")
        try:
            return {"items": find(ctx.records, given["words"])}
        except RecordError as exc:
            raise CapabilityError(str(exc)) from exc

    def verify(ctx: CapabilityContext, given: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        same = run(ctx, given) == output
        return VerificationResult(same, "read again, the same" if same else "something changed meanwhile")

    def answer(ctx: CapabilityContext, given: dict[str, Any], output: dict[str, Any]) -> list[str]:
        return [f"- #{each['id']} {each['title']}: {each['text']}  [{each['link']}]" for each in output["items"]] or ["No kept page has these words."]

    return [Capability(id="history.pages", description="Search web pages that the user kept to read later.", args={"words": ArgSpec("str", "words of the page", required=True, max_length=200)},
                       risk=frozenset({"read"}), permission="read the web pages you kept", idempotency="read-only; safe to retry", rollback="none needed (read-only)", run_fn=run, verify_fn=verify,
                       answer_fn=answer, timeout_s=20.0, on_shelf=True, examples=(("which page that I kept is about solar panels", {"words": "solar panels"}),), phrases=("read later", "kept pages"),
                       log_fn=lambda value: {key: each if key in ("capability", "stage", "reasons") else "(not kept)" for key, each in value.items()} if isinstance(value, dict) else value,
                       preview_fn=lambda given, ctx: {"mutates": False, "effect": "read the web pages you kept"})]
