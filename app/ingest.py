"""Load Markdown documents and split them into sections with metadata."""

import re
from dataclasses import dataclass
from pathlib import Path

FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)
HEADING = re.compile(r"^(#{2,3})\s+(.*)$")
# Summary chapters that repeat facts from the main text (glossary, FAQ, appendices).
# They stay searchable but rank below the section that actually owns the fact.
REFERENCE_CHAPTER = re.compile(r"glossary|frequently asked|appendi", re.I)


@dataclass(frozen=True)
class Section:
    doc_id: str
    title: str
    team: str
    version: str
    date: str
    section_id: str
    heading: str
    chapter: str
    text: str
    reference: bool

    @property
    def embed_text(self) -> str:
        path = " > ".join(dict.fromkeys([self.title, self.chapter, self.heading]))
        return f"{path}\n{self.text}"


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in re.findall(r"\d+", version))


def _parse(path: Path) -> tuple[dict, str]:
    raw = path.read_text(encoding="utf-8")
    match = FRONT_MATTER.match(raw)
    if not match:
        raise ValueError(f"{path.name}: missing front matter")
    meta = dict(line.split(":", 1) for line in match.group(1).splitlines() if ":" in line)
    return {k.strip(): v.strip() for k, v in meta.items()}, raw[match.end():]


def _split(meta: dict, body: str, level: str) -> list[Section]:
    """Split on ## chapters, and on ### subsections when level == "subsection"."""
    depth = 3 if level == "subsection" and re.search(r"^###\s", body, re.M) else 2
    sections, chapter, heading, lines = [], "", "", []

    def flush():
        text = "\n".join(lines).strip()
        if heading and text:
            sections.append(Section(
                doc_id=meta["doc_id"], title=meta["title"], team=meta["team"],
                version=meta["version"], date=meta["date"],
                section_id=slugify(heading), heading=heading, chapter=chapter, text=text,
                reference=bool(REFERENCE_CHAPTER.search(chapter)),
            ))

    for line in body.splitlines():
        m = HEADING.match(line)
        if m and len(m.group(1)) <= depth:
            flush()
            lines = []
            heading = m.group(2).strip()
            if len(m.group(1)) == 2:
                chapter = heading
        else:
            lines.append(line)
    flush()
    return sections


def load_sections(data_dir: str | Path, level: str = "subsection") -> list[Section]:
    """Parse every document, keeping only the latest version of each doc_id."""
    latest: dict[str, tuple[dict, str]] = {}
    for path in sorted(Path(data_dir).glob("*.md")):
        meta, body = _parse(path)
        current = latest.get(meta["doc_id"])
        if current is None or _version_key(meta["version"]) > _version_key(current[0]["version"]):
            latest[meta["doc_id"]] = (meta, body)
    return [s for meta, body in latest.values() for s in _split(meta, body, level)]
