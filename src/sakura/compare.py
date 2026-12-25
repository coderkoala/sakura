"""Read-only comparison of two documents or two spreadsheets.

Text documents and PDF/DOCX/EPUB (through the same local extractors as the document index)
are compared line by line. CSV/TSV and XLSX spreadsheets are compared cell by cell per
sheet. Nothing is modified.
"""

import csv
import difflib
import io
import re
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from .capabilities import (
    ArgSpec,
    Capability,
    CapabilityContext,
    CapabilityError,
    check_sensitive_path,
    is_sensitive_path,
    resolve_path,
)
from .documents import (
    TEXT_EXTENSIONS,
    _extract_text,
    _Skip,
)
from .verify import VerificationResult

SPREADSHEET_EXTS = frozenset({".csv", ".tsv", ".xlsx"})
DOCUMENT_EXTS = TEXT_EXTENSIONS | frozenset({".pdf", ".docx", ".epub"})
MAX_COMPARE_BYTES = 20 * 1024 * 1024
MAX_XLSX_XML_BYTES = 16 * 1024 * 1024
MAX_SHEET_ROWS = 20000
MAX_SHEET_COLS = 256
MAX_SAMPLE_CHANGES = 20


def _resolve_pair(args: dict[str, Any], ctx: CapabilityContext) -> tuple[Path, Path]:
    left = resolve_path(args["left"], ctx.cwd)
    right = resolve_path(args["right"], ctx.cwd)
    for path in (left, right):
        check_sensitive_path(path)
        if not path.exists():
            raise CapabilityError(f"there is no {path}")
        if not path.is_file():
            raise CapabilityError(f"not a file: {path}")
        if path.stat().st_size > MAX_COMPARE_BYTES:
            raise CapabilityError(f"file is larger than {MAX_COMPARE_BYTES // (1024 * 1024)} MiB: {path}")
    return left, right


def _kind(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in SPREADSHEET_EXTS:
        return "spreadsheet"
    if suffix in DOCUMENT_EXTS:
        return "document"
    raise CapabilityError(f"unsupported file type for comparison: {path.suffix or '(none)'} ({path})")


# ---------------------------------------------------------------------------
# spreadsheets


def _column_index(cell_ref: str) -> int:
    letters = re.match(r"[A-Za-z]+", cell_ref)
    if not letters:
        return 0
    value = 0
    for char in letters.group(0).upper():
        value = value * 26 + (ord(char) - ord("A") + 1)
    return value


def _column_name(index: int) -> str:
    if index < 1:
        return "A"
    name = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        name = chr(ord("A") + remainder) + name
    return name


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _xlsx_xml(archive: zipfile.ZipFile, name: str) -> ElementTree.Element | None:
    try:
        info = archive.getinfo(name)
    except KeyError:
        return None
    if info.file_size > MAX_XLSX_XML_BYTES:
        raise CapabilityError(f"spreadsheet part is too large: {name}")
    data = archive.read(name)
    try:
        return ElementTree.fromstring(data)
    except ElementTree.ParseError as exc:
        raise CapabilityError(f"invalid spreadsheet XML in {name}: {exc}") from exc


def _read_xlsx(path: Path) -> dict[str, dict[tuple[int, int], str]]:
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise CapabilityError(f"could not open spreadsheet {path}: {exc}") from exc
    with archive:
        shared: list[str] = []
        shared_root = _xlsx_xml(archive, "xl/sharedStrings.xml")
        if shared_root is not None:
            for item in shared_root:
                if _local_tag(item.tag) == "si":
                    shared.append("".join(node.text or "" for node in item.iter() if _local_tag(node.tag) == "t"))
        workbook = _xlsx_xml(archive, "xl/workbook.xml")
        if workbook is None:
            raise CapabilityError(f"not a valid XLSX workbook (missing xl/workbook.xml): {path}")
        rels: dict[str, str] = {}
        rels_root = _xlsx_xml(archive, "xl/_rels/workbook.xml.rels")
        if rels_root is not None:
            for item in rels_root:
                if _local_tag(item.tag) == "Relationship":
                    target = item.attrib.get("Target", "")
                    if target.startswith("/"):
                        target = target.lstrip("/")
                    elif not target.startswith("xl/"):
                        target = "xl/" + target
                    rels[item.attrib.get("Id", "")] = target
        sheets: dict[str, dict[tuple[int, int], str]] = {}
        for node in workbook.iter():
            if _local_tag(node.tag) != "sheet":
                continue
            name = node.attrib.get("name", "Sheet")
            rel_id = None
            for key, value in node.attrib.items():
                if _local_tag(key) == "id":
                    rel_id = value
                    break
            target = rels.get(rel_id or "")
            if not target:
                continue
            root = _xlsx_xml(archive, target)
            if root is None:
                continue
            cells: dict[tuple[int, int], str] = {}
            row_number = 0
            for row in root.iter():
                if _local_tag(row.tag) != "row":
                    continue
                parsed_row = int(row.attrib.get("r") or row_number + 1)
                row_number = parsed_row
                if parsed_row > MAX_SHEET_ROWS:
                    break
                col_fallback = 0
                for cell in row:
                    if _local_tag(cell.tag) != "c":
                        continue
                    ref = cell.attrib.get("r", "")
                    column = _column_index(ref) if ref else col_fallback + 1
                    col_fallback = column
                    if column > MAX_SHEET_COLS:
                        continue
                    kind = cell.attrib.get("t", "")
                    value = ""
                    if kind == "inlineStr":
                        value = "".join(
                            node.text or "" for node in cell.iter() if _local_tag(node.tag) == "t"
                        )
                    else:
                        raw = ""
                        for child in cell:
                            if _local_tag(child.tag) == "v":
                                raw = child.text or ""
                                break
                        if kind == "s":
                            try:
                                value = shared[int(raw)]
                            except (ValueError, IndexError):
                                value = ""
                        elif kind == "b":
                            value = "TRUE" if raw == "1" else "FALSE"
                        else:
                            value = raw
                    if value != "":
                        cells[(parsed_row, column)] = value
            sheets[name] = cells
        if not sheets:
            raise CapabilityError(f"no worksheets found in {path}")
        return sheets


def _read_delimited(path: Path) -> dict[str, dict[tuple[int, int], str]]:
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise CapabilityError(f"could not read spreadsheet {path}: {exc}") from exc
    cells: dict[tuple[int, int], str] = {}
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    for row_number, row in enumerate(reader, 1):
        if row_number > MAX_SHEET_ROWS:
            break
        for column, value in enumerate(row[:MAX_SHEET_COLS], 1):
            if value != "":
                cells[(row_number, column)] = value
    return {"Sheet1": cells}


def _read_spreadsheet(path: Path) -> dict[str, dict[tuple[int, int], str]]:
    if path.suffix.lower() == ".xlsx":
        return _read_xlsx(path)
    return _read_delimited(path)


def _sheet_shape(cells: dict[tuple[int, int], str]) -> tuple[int, int]:
    if not cells:
        return 0, 0
    rows = max(row for row, _ in cells)
    columns = max(column for _, column in cells)
    return rows, columns


def _compare_spreadsheets(left: Path, right: Path, max_changes: int) -> dict[str, Any]:
    left_sheets = _read_spreadsheet(left)
    right_sheets = _read_spreadsheet(right)
    sheet_rows: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []
    total_differences = 0
    left_only = [name for name in left_sheets if name not in right_sheets]
    right_only = [name for name in right_sheets if name not in left_sheets]
    for name in left_only:
        sheet_rows.append({"sheet": name, "status": "left_only"})
        total_differences += 1
        if len(changes) < max_changes:
            changes.append({"sheet": name, "cell": "-", "change": "removed sheet"})
    for name in right_only:
        sheet_rows.append({"sheet": name, "status": "right_only"})
        total_differences += 1
        if len(changes) < max_changes:
            changes.append({"sheet": name, "cell": "-", "change": "added sheet"})
    for name in left_sheets:
        if name not in right_sheets:
            continue
        a, b = left_sheets[name], right_sheets[name]
        a_rows, a_cols = _sheet_shape(a)
        b_rows, b_cols = _sheet_shape(b)
        keys = sorted(set(a) | set(b), key=lambda key: (key[0], key[1]))
        differences = 0
        for key in keys:
            if a.get(key, "") == b.get(key, ""):
                continue
            differences += 1
            total_differences += 1
            if len(changes) < max_changes:
                cell = f"{_column_name(key[1])}{key[0]}"
                if key not in a:
                    change = f'added "{b[key][:120]}"'
                elif key not in b:
                    change = f'removed "{a[key][:120]}"'
                else:
                    change = f'left "{a[key][:80]}" -> right "{b[key][:80]}"'
                changes.append({"sheet": name, "cell": cell, "change": change})
        sheet_rows.append(
            {
                "sheet": name,
                "status": "common",
                "left_shape": [a_rows, a_cols],
                "right_shape": [b_rows, b_cols],
                "differences": differences,
            }
        )
    return {
        "kind": "spreadsheets",
        "left": str(left),
        "right": str(right),
        "identical": total_differences == 0,
        "differences": total_differences,
        "sheets": sheet_rows,
        "left_only_sheets": left_only,
        "right_only_sheets": right_only,
        "changes": changes[:max_changes],
        "changes_truncated": total_differences > len(changes[:max_changes]),
    }


# ---------------------------------------------------------------------------
# documents


def _compare_documents(left: Path, right: Path, max_changes: int) -> dict[str, Any]:
    texts: list[str] = []
    for path in (left, right):
        try:
            text, source_kind = _extract_text(path)
        except _Skip as exc:
            raise CapabilityError(f"could not read {path}: {exc.reason}") from exc
        texts.append(text)
    left_lines = texts[0].splitlines()
    right_lines = texts[1].splitlines()
    matcher = difflib.SequenceMatcher(a=left_lines, b=right_lines, autojunk=False)
    added = removed = 0
    changes: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag in ("delete", "replace"):
            for offset in range(i1, i2):
                removed += 1
                if len(changes) < max_changes:
                    changes.append(
                        {"op": "-", "line": offset + 1, "text": left_lines[offset][:200]}
                    )
        if tag in ("insert", "replace"):
            for offset in range(j1, j2):
                added += 1
                if len(changes) < max_changes:
                    changes.append(
                        {"op": "+", "line": offset + 1, "text": right_lines[offset][:200]}
                    )
    return {
        "kind": "documents",
        "left": str(left),
        "right": str(right),
        "identical": added == 0 and removed == 0,
        "left_lines": len(left_lines),
        "right_lines": len(right_lines),
        "added_lines": added,
        "removed_lines": removed,
        "changes": changes,
        "changes_truncated": added + removed > len(changes),
    }


def _compare_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    left, right = _resolve_pair(args, ctx)
    left_kind, right_kind = _kind(left), _kind(right)
    if left_kind != right_kind:
        raise CapabilityError(
            f"cannot compare a {left_kind} with a {right_kind}; pass two documents or two spreadsheets"
        )
    max_changes = int(args.get("max_changes", 10))
    if left_kind == "spreadsheet":
        result = _compare_spreadsheets(left, right, max_changes)
    else:
        result = _compare_documents(left, right, max_changes)
    return result


def _compare_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    left = resolve_path(args["left"], ctx.cwd)
    right = resolve_path(args["right"], ctx.cwd)
    return {
        "mutates": False,
        "left": str(left),
        "right": str(right),
        "effect": "read two files and show their differences; change nothing",
    }


def _compare_answer(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    left = Path(output["left"]).name
    right = Path(output["right"]).name
    changes = output.get("changes") or []
    if output.get("kind") == "documents":
        if output.get("identical"):
            lines = [
                f"Compare: {left} vs {right} — identical ({output.get('left_lines', 0)} lines each).",
                "Nothing was changed.",
            ]
            return lines
        lines = [
            f"Compare: {left} vs {right} — different.",
            f"Lines: {output.get('left_lines', 0)} vs {output.get('right_lines', 0)}; "
            f"{output.get('added_lines', 0)} added, {output.get('removed_lines', 0)} removed.",
        ]
        for item in changes:
            lines.append(f"  {item['op']} line {item['line']}: {item['text']}")
        hidden = int(output.get("added_lines", 0)) + int(output.get("removed_lines", 0)) - len(changes)
        if hidden > 0:
            lines.append(f"  ... and {hidden} more changed lines.")
        lines.append("Nothing was changed.")
        return lines
    sheet_rows = output.get("sheets") or []
    summary = ", ".join(
        f"{row['sheet']} ({row['status']})" if row["status"] != "common" else f"{row['sheet']} ({row['differences']} diffs)"
        for row in sheet_rows[:6]
    )
    if output.get("identical"):
        lines = [f"Compare: {left} vs {right} — identical ({summary or 'no differences'}).", "Nothing was changed."]
        return lines
    lines = [
        f"Compare: {left} vs {right} — different ({output.get('differences', 0)} difference(s)).",
        f"Sheets: {summary or '-'}.",
    ]
    for item in changes:
        lines.append(f"  {item['sheet']}!{item['cell']}: {item['change']}")
    if output.get("changes_truncated"):
        lines.append("  ... more differences not shown.")
    lines.append("Nothing was changed.")
    return lines


def _compare_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    left = Path(str(output.get("left") or ""))
    right = Path(str(output.get("right") or ""))
    for path in (left, right):
        if is_sensitive_path(path) or not path.is_file():
            return VerificationResult(False, f"compared file missing or sensitive: {path}")
    if output.get("kind") not in ("documents", "spreadsheets"):
        return VerificationResult(False, "compare result kind invalid")
    if not isinstance(output.get("identical"), bool) or not isinstance(output.get("changes"), list):
        return VerificationResult(False, "compare result structure invalid")
    if output["identical"] and output["changes"]:
        return VerificationResult(False, "identical comparison lists changes")
    if output.get("kind") == "documents":
        added, removed = output.get("added_lines"), output.get("removed_lines")
        if not isinstance(added, int) or not isinstance(removed, int):
            return VerificationResult(False, "document comparison counts invalid")
        if output["identical"] != (added == 0 and removed == 0):
            return VerificationResult(False, "document comparison identical flag disagrees with counts")
    if output.get("kind") == "spreadsheets":
        total = output.get("differences")
        if not isinstance(total, int) or output["identical"] != (total == 0):
            return VerificationResult(False, "spreadsheet comparison counts invalid")
    return VerificationResult(True, f"comparison verified: {'identical' if output['identical'] else 'different'}")


def compare_capability() -> Capability:
    return Capability(
        id="docs.compare",
        description="Compare two documents (text/PDF/DOCX/EPUB) or two spreadsheets (CSV/TSV/XLSX) read-only.",
        args={
            "left": ArgSpec("str", "first document or spreadsheet path", required=True),
            "right": ArgSpec("str", "second document or spreadsheet path", required=True),
            "max_changes": ArgSpec(
                "int", "maximum changes to show", default=10, min_value=1, max_value=MAX_SAMPLE_CHANGES
            ),
        },
        risk=frozenset({"read"}),
        permission="read two document or spreadsheet files and show differences",
        idempotency="read-only; safe to retry",
        rollback="none needed (read-only)",
        preview_fn=_compare_preview,
        run_fn=_compare_run,
        verify_fn=_compare_verify,
        timeout_s=20.0,
        on_shelf=True,
        examples=(
            ("compare report.txt and report-v2.txt", {"left": "report.txt", "right": "report-v2.txt"}),
            ("compare report.pdf and report-final.pdf", {"left": "report.pdf", "right": "report-final.pdf"}),
            ("compare old.docx and new.docx", {"left": "old.docx", "right": "new.docx"}),
            ("compare budget.csv and budget-new.csv", {"left": "budget.csv", "right": "budget-new.csv"}),
            ("compare old.xlsx and new.xlsx", {"left": "old.xlsx", "right": "new.xlsx"}),
            ("compare draft.md with final.md", {"left": "draft.md", "right": "final.md"}),
            ("diff report.txt and report-v2.txt", {"left": "report.txt", "right": "report-v2.txt"}),
            ("what changed between old.xlsx and new.xlsx", {"left": "old.xlsx", "right": "new.xlsx"}),
            ("what is the difference between report.pdf and report-v2.pdf", {"left": "report.pdf", "right": "report-v2.pdf"}),
            ("compare a.csv and b.csv", {"left": "a.csv", "right": "b.csv"}),
        ),
        aliases=(("with", "and"), ("vs", "and"), ("versus", "and")),
        answer_fn=_compare_answer,
    )


def compare_capabilities() -> list[Capability]:
    return [compare_capability()]
