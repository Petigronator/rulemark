"""Writes THIRD_PARTY_LICENSES.txt into the built app folder.

Which packages are in the app is read from PyInstaller's own module list (PYZ-00.toc)
plus the compiled modules in _internal, mapped to installed distributions, so the file
cannot drift from what is really shipped.

Usage: python scripts/make_licenses.py dist/Rulemark build/rulemark/PYZ-00.toc
"""
import ast
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).parent.parent
LICENCE_FILE_HINTS = ("licen", "copying", "notice")


def top_level_names(toc: Path) -> set[str]:
    # Real file layout: (path_to_pyz, [(module_name, source_path, typecode), ...])
    _pyz_path, entries = ast.literal_eval(toc.read_text(encoding="utf-8"))
    return {entry[0].split(".")[0] for entry in entries}


def compiled_names(bundle: Path) -> set[str]:
    internal = bundle / "_internal"
    names = {p.name for p in internal.iterdir() if p.is_dir()}
    names |= {p.name.split(".")[0] for p in internal.glob("*.pyd")}
    return names


def distributions_for(modules: set[str]) -> set[str]:
    mapping = metadata.packages_distributions()
    found: set[str] = set()
    for module in modules:
        for dist in mapping.get(module, []):
            if dist.lower() != "rulemark":
                found.add(dist)
    return found


def section_for(dist_name: str) -> str:
    dist = metadata.distribution(dist_name)
    meta = dist.metadata
    header = f"{meta['Name']} {meta['Version']}"
    licence = meta.get("License-Expression") or meta.get("License") or ""
    if len(licence) > 100:  # some packages paste the whole text here; the file below has it
        licence = ""
    texts = []
    for f in dist.files or []:
        if any(h in f.name.lower() for h in LICENCE_FILE_HINTS) and f.suffix.lower() in ("", ".txt", ".md", ".rst"):
            try:
                texts.append(Path(dist.locate_file(f)).read_text(encoding="utf-8", errors="replace").strip())
            except (OSError, FileNotFoundError):
                continue
    body = "\n\n".join(dict.fromkeys(texts)) or "(no licence file shipped by the package)"
    return f"{header}  [{licence or 'see text'}]\n{'-' * 72}\n{body}\n"


def build(bundle: Path, toc: Path) -> str:
    modules = top_level_names(toc) | compiled_names(bundle)
    parts = [
        ("Rulemark: third-party licences\n"
         "This demo bundles the open-source software below. Each package's own licence\n"
         "text follows. Rulemark itself is MIT-licensed (first section).\n"),
        "Rulemark\n" + "-" * 72 + "\n" + (ROOT / "LICENSE").read_text(encoding="utf-8").strip() + "\n",
    ]
    vendor = ROOT / "rulemark" / "static" / "vendor"
    parts.append(
        "TradingView Lightweight Charts (rulemark/static/vendor)\n" + "-" * 72 + "\n"
        + (vendor / "NOTICE-lightweight-charts.txt").read_text(encoding="utf-8").strip() + "\n\n"
        + (vendor / "LICENSE-lightweight-charts.txt").read_text(encoding="utf-8").strip() + "\n"
    )
    parts.append(
        "Python " + sys.version.split()[0] + " runtime and standard library\n" + "-" * 72
        + "\nPython Software Foundation License. https://docs.python.org/3/license.html\n"
    )
    parts += [section_for(d) for d in sorted(distributions_for(modules), key=str.lower)]
    return "\n\n".join(parts)


def main(argv: list[str]) -> int:
    bundle, toc = Path(argv[1]), Path(argv[2])
    out = bundle / "THIRD_PARTY_LICENSES.txt"
    out.write_text(build(bundle, toc), encoding="utf-8")
    print(f"make_licenses: wrote {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
