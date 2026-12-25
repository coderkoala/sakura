"""Installed Debian packages and which package owns a file."""

from sakura import kit

PACKAGE_NAME = r"[a-z0-9][a-z0-9+.-]{0,63}"


def _read_info(ctx, name):
    said = kit.run(ctx, "dpkg-query", "--show", "--showformat=${Status}\t${Version}\t${Architecture}\n", name, ok=(0, 1)).strip()
    if not said:
        return {"name": name, "installed": False}
    parts = said.split("\t")
    status = parts[0] if parts else ""
    version = parts[1] if len(parts) > 1 else ""
    architecture = parts[2] if len(parts) > 2 else ""
    return {
        "name": name,
        "installed": status == "install ok installed",
        "status": status,
        "version": version,
        "architecture": architecture,
    }


@kit.capability(
    "packages.info",
    "Show whether a Debian package is installed and which version it has",
    says=[
        ("what version of bash is installed", {"name": "bash"}),
        ("which version of git is installed", {"name": "git"}),
        ("is the bash package installed", {"name": "bash"}),
        ("package version of vim", {"name": "vim"}),
        ("what package version of curl is installed", {"name": "curl"}),
    ],
    args={"name": kit.text("the package name, such as bash", 64, pattern=PACKAGE_NAME)},
    needs={"dpkg-query": "dpkg"},
)
def info(ctx, name):
    return _read_info(ctx, name)


@info.check
def _(ctx, output, name):
    current = _read_info(ctx, name)
    installed = current.get("installed")
    return current == output, (f"{name} {current.get('version')} is installed" if installed else f"{name} is not installed")


@info.answer
def _(ctx, output, name):
    if output.get("installed"):
        arch = f" ({output['architecture']})" if output.get("architecture") else ""
        return f"Package {name}: version {output.get('version') or 'unknown'}{arch} installed."
    return f"Package {name}: not installed."


def owners(ctx, path):
    said = kit.run(ctx, "dpkg", "--search", "--", path, ok=(0, 1))
    found = sorted({
        part.strip()
        for line in said.splitlines() if ": " in line
        for part in line.partition(": ")[0].split(",")
        if part.strip()
    })
    if not found:
        raise kit.Fail(f"no installed package owns {path}")
    return found


@kit.capability(
    "packages.owner",
    "Show which Debian package owns a file",
    says=[
        ("which package owns notes.txt", {"path": "notes.txt"}),
        ("what package owns report.pdf", {"path": "report.pdf"}),
        ("which package owns the file archive.zip", {"path": "archive.zip"}),
        ("package owner of download.bin", {"path": "download.bin"}),
    ],
    args={"path": kit.path("the file")},
    needs={"dpkg": "dpkg"},
)
def owner(ctx, path):
    return {"path": path, "packages": owners(ctx, path)}


@owner.check
def _(ctx, output, path):
    try:
        current = owners(ctx, path)
    except kit.Fail:
        return False, f"no installed package owns {path} any more"
    return current == output.get("packages"), f"owned by {', '.join(current)}"


@owner.answer
def _(ctx, output, path):
    return f"{path} is owned by package {', '.join(output.get('packages') or [])}."
