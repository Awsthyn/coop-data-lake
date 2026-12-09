"""evals/RESULTS.md holds one section per evaluation; each eval rewrites only its own."""

from pathlib import Path

RESULTS = Path("evals/RESULTS.md")
TITLE = "# Resultados de las evaluaciones"


def write_section(key: str, body: str, path: Path = RESULTS) -> None:
    """Replace the section `key` (or append it) and keep every other section as it was."""
    start, end = f"<!-- seccion:{key} -->", f"<!-- /seccion:{key} -->"
    text = path.read_text(encoding="utf-8") if path.exists() else f"{TITLE}\n"
    block = f"{start}\n{body.strip()}\n{end}"
    if start in text and end in text:
        before, rest = text.split(start, 1)
        _, after = rest.split(end, 1)
        text = before + block + after
    else:
        text = text.rstrip() + "\n\n" + block + "\n"
    path.write_text(text, encoding="utf-8")
