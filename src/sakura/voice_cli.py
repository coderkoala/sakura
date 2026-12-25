"""CLI for explicit local voice/phone transcripts and deterministic action suggestions."""

import sys
from datetime import timedelta
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json, provenance_execution
from .contacts import city_today
from .db import utc_now
from .speech import SpeechError, transcribe_audio
from .voice import (
    MAX_FILE_BYTES,
    VoiceError,
    clean_transcript_bytes,
    extract_voice_suggestions,
    format_memo,
    memo_summary,
    read_transcript_file,
    suggestion_lines,
    voice_actions_lines,
    voice_memos_lines,
)


def _when(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = raw.strip().lower()
    if text == "today":
        return city_today().isoformat()
    if text == "yesterday":
        return (city_today() - timedelta(days=1)).isoformat()
    return raw.strip()


def _clear_token(raw: str) -> bool:
    return raw.strip().lower() in ("none", "null", "clear", "-")


def _add_capture_flags(sp: Any, *, duration_type: Any = int) -> None:
    sp.add_argument("--title", default="")
    sp.add_argument("--source", default="voice")
    sp.add_argument("--recorded-at", help="recorded time ISO-8601, YYYY-MM-DD, today or yesterday")
    sp.add_argument("--language", default="")
    sp.add_argument("--duration", type=duration_type, default=None, help="recording duration in seconds")
    sp.add_argument("--origin", default="", help="optional origin label (file basename by default for import)")
    _add_json(sp)


def _add_window_flags(sp: Any) -> None:
    sp.add_argument("--days", type=int, default=None, help="look back this many local days (default 7)")
    sp.add_argument("--on", help="report window ending on this date YYYY-MM-DD (default today)")
    sp.add_argument("--source", help="only memos from this source label")
    sp.add_argument("--limit", type=int, default=None, help="maximum entries to return (default 20)")
    _add_json(sp)


def add_parser(sub: Any) -> None:
    parser = sub.add_parser(
        "voice",
        help="explicit local voice/phone transcripts with deterministic action suggestions",
    )
    vs = parser.add_subparsers(dest="voice_command")

    sp = vs.add_parser("add", help="save one transcript typed on the command line")
    sp.add_argument("text", nargs="+", help="transcript text")
    _add_capture_flags(sp)

    sp = vs.add_parser("import", help="import a UTF-8 transcript file (.txt/.md/.srt/.vtt) or - for stdin")
    sp.add_argument("path", help="transcript file path, or - to read stdin")
    _add_capture_flags(sp)

    sp = vs.add_parser(
        "transcribe",
        help="transcribe an audio file locally via the configured loopback speech role, then save the transcript",
    )
    sp.add_argument("path", help="audio file (wav/mp3/m4a/ogg/flac/webm/...)")
    _add_capture_flags(sp)

    sp = vs.add_parser("list", help="list voice/phone memos newest first")
    sp.add_argument("--source")
    sp.add_argument("--limit", type=int, default=50)
    _add_json(sp)

    sp = vs.add_parser("show", help="show one memo with its full transcript and action suggestions")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = vs.add_parser("edit", help="edit a memo title, transcript or metadata")
    sp.add_argument("id", type=int)
    sp.add_argument("--title")
    sp.add_argument("--transcript", help="replacement transcript text")
    sp.add_argument("--file", help="replacement transcript from a UTF-8 file")
    sp.add_argument("--source")
    sp.add_argument("--recorded-at", help="ISO-8601 timestamp, YYYY-MM-DD, today or yesterday")
    sp.add_argument("--language", help="language label, or none to clear")
    sp.add_argument("--duration", help="duration seconds, or none to clear")
    sp.add_argument("--origin", help="origin label, or none to clear")
    _add_json(sp)

    sp = vs.add_parser("extract", help="show deterministic action suggestions for one memo (read-only)")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = vs.add_parser("accept", help="explicitly accept one suggestion into commitments or captures/jobs/calendar")
    sp.add_argument("id", type=int)
    sp.add_argument("index", type=int)
    _add_json(sp)

    sp = vs.add_parser("delete", help="delete a memo (secure vacuum)")
    sp.add_argument("id", type=int)
    _add_json(sp)

    sp = vs.add_parser("recent", help="recent voice memos via the verified voice.memos capability")
    _add_window_flags(sp)

    sp = vs.add_parser("actions", help="action suggestions from recent memos via verified voice.actions")
    _add_window_flags(sp)

    parser.set_defaults(func=_cmd_voice)


def _read_stdin_transcript() -> str:
    raw = sys.stdin.buffer.read(MAX_FILE_BYTES + 1)
    return clean_transcript_bytes(raw)


def _window_payload(args: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    if args.days is not None:
        payload["days"] = args.days
    if args.on:
        payload["on"] = args.on
    if args.source:
        payload["source"] = args.source
    if args.limit is not None:
        payload["limit"] = args.limit
    return payload


def _accepted_human(payload: dict[str, Any]) -> str:
    memo_id = payload["memo_id"]
    index = payload["index"]
    if payload["kind"] == "commitment":
        created = payload["created"]
        line = f"Accepted suggestion #{index} from voice memo #{memo_id} -> commitment #{created['id']}: {created['task']}"
        if created.get("due_date"):
            line += f" (due {created['due_date']})"
        return line
    return (
        f"Accepted suggestion #{index} from voice memo #{memo_id} -> "
        f"{payload['destination']} #{payload['target_ref']} "
        f"(capture #{payload['capture']['id']})"
    )


def _cmd_voice(app: SakuraApp, args: Any) -> int:
    try:
        sub = getattr(args, "voice_command", None)
        if sub is None:
            raise VoiceError(
                "usage: sakura voice add|import|transcribe|list|show|edit|extract|accept|delete|recent|actions ..."
            )
        if sub == "transcribe":
            result = transcribe_audio(
                app.config, args.path, language=args.language or ""
            )
            item = app.voice.add(
                result["text"],
                title=args.title or "",
                source=args.source,
                recorded_at=_when(args.recorded_at),
                language=args.language or "",
                duration_s=args.duration,
                origin=args.origin or result["filename"],
            )
            suggestions = extract_voice_suggestions(item)
            if args.json:
                _emit_json({**item, "suggestions": suggestions})
            else:
                print(
                    f"Transcribed voice memo #{item['id']}: {item['title']} "
                    f"({item['source']}, {len(item['transcript'])} chars, "
                    f"{len(suggestions)} action suggestion(s), from {item['origin']})"
                )
            return 0
        if sub in ("add", "import"):
            if sub == "add":
                text = " ".join(args.text)
                item = app.voice.add(
                    text,
                    title=args.title or "",
                    source=args.source,
                    recorded_at=_when(args.recorded_at),
                    language=args.language or "",
                    duration_s=args.duration,
                    origin=args.origin or "",
                )
            elif args.path == "-":
                text = _read_stdin_transcript()
                item = app.voice.add(
                    text,
                    title=args.title or "",
                    source=args.source,
                    recorded_at=_when(args.recorded_at),
                    language=args.language or "",
                    duration_s=args.duration,
                    origin=args.origin or "stdin",
                )
            else:
                item = app.voice.import_file(
                    args.path,
                    title=args.title or "",
                    source=args.source,
                    recorded_at=_when(args.recorded_at),
                    language=args.language or "",
                    duration_s=args.duration,
                    origin=args.origin or "",
                )
            suggestions = extract_voice_suggestions(item)
            if args.json:
                _emit_json({**item, "suggestions": suggestions})
            else:
                verb = "Saved" if sub == "add" else "Imported"
                print(
                    f"{verb} voice memo #{item['id']}: {item['title']} "
                    f"({item['source']}, {len(item['transcript'])} chars, "
                    f"{len(suggestions)} action suggestion(s))"
                )
            return 0
        if sub == "list":
            items = app.voice.list(source=args.source, limit=args.limit)
            if args.json:
                _emit_json([memo_summary(item) for item in items])
            else:
                for item in items:
                    print(format_memo(item))
                if not items:
                    print("No voice memos.")
            return 0
        if sub == "show":
            item = app.voice.get(args.id)
            suggestions = extract_voice_suggestions(item)
            if args.json:
                _emit_json({**item, "suggestions": suggestions})
            else:
                print(format_memo(item))
                print("transcript:")
                for line in item["transcript"].splitlines():
                    print(f"  {line}")
                print("action suggestions:")
                for line in suggestion_lines(suggestions):
                    print(f"  {line}")
            return 0
        if sub == "edit":
            changes: dict[str, Any] = {}
            if args.title is not None:
                changes["title"] = args.title
            if args.transcript is not None and args.file is not None:
                raise VoiceError("pass --transcript or --file, not both")
            if args.transcript is not None:
                changes["transcript"] = args.transcript
            if args.file is not None:
                changes["transcript"], _name = read_transcript_file(args.file)
            if args.source is not None:
                changes["source"] = args.source
            if args.recorded_at is not None:
                changes["recorded_at"] = _when(args.recorded_at)
            if args.language is not None:
                changes["language"] = "" if _clear_token(args.language) else args.language
            if args.duration is not None:
                if _clear_token(args.duration):
                    changes["duration_s"] = None
                else:
                    try:
                        changes["duration_s"] = int(args.duration)
                    except ValueError as exc:
                        raise VoiceError("voice duration_s must be an integer between 1 and 86400 seconds") from exc
            if args.origin is not None:
                changes["origin"] = "" if _clear_token(args.origin) else args.origin
            if not changes:
                raise VoiceError("no changes given")
            item = app.voice.edit(args.id, **changes)
            if args.json:
                _emit_json(item)
            else:
                print(f"Updated voice memo #{item['id']}.")
                print(format_memo(item))
            return 0
        if sub == "extract":
            item = app.voice.get(args.id)
            suggestions = extract_voice_suggestions(item)
            if args.json:
                _emit_json(
                    {"memo_id": item["id"], "title": item["title"], "suggestions": suggestions}
                )
            else:
                print(f"Action suggestions for voice memo #{item['id']} — {item['title']}:")
                for line in suggestion_lines(suggestions):
                    print(line)
            return 0
        if sub == "accept":
            item = app.voice.get(args.id)
            suggestions = extract_voice_suggestions(item)
            if not 1 <= args.index <= len(suggestions):
                range_hint = f" (available: 1..{len(suggestions)})" if suggestions else " (no suggestions)"
                raise VoiceError(f"voice memo #{item['id']} has no suggestion #{args.index}{range_hint}")
            suggestion = suggestions[args.index - 1]
            if suggestion["kind"] == "commitment":
                created = app.commitments.add(
                    suggestion["task"],
                    due_date=suggestion.get("due_date"),
                    due_text=suggestion.get("due_text", ""),
                    text=suggestion.get("quote") or suggestion["task"],
                    direction=suggestion.get("direction", "unknown"),
                    source=f"voice:{item['id']}",
                    now=utc_now(),
                )
                payload: dict[str, Any] = {
                    "memo_id": item["id"],
                    "index": args.index,
                    "kind": "commitment",
                    "destination": "todo",
                    "suggestion": suggestion,
                    "created": created,
                    "target_ref": str(created["id"]),
                }
            else:
                capture = app.captures.add(
                    suggestion["quote"], source=f"voice:{item['id']}", now=utc_now()
                )
                routed = app.captures.route(
                    capture["id"],
                    destination=suggestion["destination"],
                    overrides=suggestion["fields"],
                    memory=app.memory,
                    jobs=app.jobs,
                    calendar=app.calendar,
                    commitments=app.commitments,
                )
                payload = {
                    "memo_id": item["id"],
                    "index": args.index,
                    "kind": "capture",
                    "destination": routed["destination"],
                    "suggestion": suggestion,
                    "capture": routed["capture"],
                    "created": routed["result"],
                    "target_ref": routed["target_ref"],
                }
            if args.json:
                _emit_json(payload)
            else:
                print(_accepted_human(payload))
            return 0
        if sub == "delete":
            removed = app.voice.delete(args.id)
            if args.json:
                _emit_json({"deleted": removed, "id": args.id})
            else:
                print(f"Deleted voice memo #{args.id}." if removed else "Voice memo not found.")
            return 0 if removed else 1
        if sub in ("recent", "actions"):
            capability = "voice.memos" if sub == "recent" else "voice.actions"
            result = app.executor.execute(
                capability, _window_payload(args), actor="user", source="cli"
            )
            if args.json:
                _emit_json(result.to_dict())
            else:
                print(provenance_execution(result))
                if result.status == "succeeded" and result.output:
                    lines = (
                        voice_memos_lines(result.output)
                        if sub == "recent"
                        else voice_actions_lines(result.output)
                    )
                    for line in lines:
                        print(line)
                    if result.verification:
                        state = "passed" if result.verification.get("passed") else "failed"
                        print(f"verification: {state} — {result.verification.get('message')}")
                elif result.error:
                    print(f"error: {result.error}")
            return 0 if result.status in ("succeeded", "preview") else 1
        return 2
    except (VoiceError, SpeechError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
