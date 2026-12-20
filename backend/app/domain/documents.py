"""Reading policy documents and splitting them into chunks. Pure Python."""

from dataclasses import dataclass

VISIBILITIES = ("general", "hr", "it")
MAX_CHUNK_CHARS = 800


class DocumentFormatError(ValueError):
    pass


@dataclass(frozen=True)
class ParsedDocument:
    title: str
    department: str
    visibility: str
    version: int
    is_current: bool
    body: str


def parse_document(text: str) -> ParsedDocument:
    """A document starts with a front matter block of `key: value` lines between `---` lines."""
    lines = text.strip().splitlines()
    if not lines or lines[0].strip() != "---":
        raise DocumentFormatError("Missing front matter (the file must start with ---)")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise DocumentFormatError("Front matter is not closed with ---") from None
    meta = {}
    for line in lines[1:end]:
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    missing = {"title", "department", "visibility"} - meta.keys()
    if missing:
        raise DocumentFormatError(f"Front matter is missing: {', '.join(sorted(missing))}")
    if meta["visibility"] not in VISIBILITIES:
        raise DocumentFormatError(f"visibility must be one of {', '.join(VISIBILITIES)}")
    try:
        version = int(meta.get("version", "1"))
    except ValueError:
        raise DocumentFormatError("version must be a whole number") from None
    if meta.get("is_current", "true") not in ("true", "false"):
        raise DocumentFormatError("is_current must be true or false")
    return ParsedDocument(
        title=meta["title"],
        department=meta["department"],
        visibility=meta["visibility"],
        version=version,
        is_current=meta.get("is_current", "true") == "true",
        body="\n".join(lines[end + 1 :]).strip(),
    )


def split_into_chunks(title: str, body: str, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """Group whole lines (bullets, steps) into chunks, never splitting inside a line.
    Every chunk starts with the document title so it makes sense on its own."""
    lines = [
        line.strip()
        for line in body.splitlines()
        if line.strip() and not line.lstrip().startswith("# ")
    ]
    groups: list[list[str]] = [[]]
    size = 0
    for line in lines:
        if groups[-1] and size + len(line) > max_chars:
            groups.append([])
            size = 0
        groups[-1].append(line)
        size += len(line) + 1
    return [f"{title}\n" + "\n".join(group) for group in groups if group]
