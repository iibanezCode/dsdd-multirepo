"""Shared catalog and delta grammar with a catalog-wide stable ID index."""

from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
import re

from . import git
from .errors import Blocked, Diagnostic, Invalid
from .storage import inside

PREFIX = r"[A-Z][A-Z0-9]*"
ID = rf"{PREFIX}-(?:[RDP]\d{{2}}|\d{{3}})"
HEADING = re.compile(rf"^(#{{3,4}})\s+({ID})\s+·\s+(.+?)\s*$")
FIELD = re.compile(r"^- \*\*(.+?):\*\*\s*(.*)$")
INTERNAL = re.compile(r"^- \*\*(.+?)\*\*\s*\(internal\)(?::\s*(.*))?$")
GWT = re.compile(r"^- \*\*(Given|When|Then)\*\*\s+(.*)$")
OBSOLETE = re.compile(rf"^- ({ID}) · (.+) · obsolete\b")
EVIDENCE = re.compile(r"^(\S+)@([0-9a-f]{7,64})\s+(\S+?):(\d+)(?:\s+·\s+(.+))?$")
DELTA_FIELDS = {"Delta", "Change", "Task", "Requirement", "Origin", "Destination", "Kind"}
KINDS = {"case": 4, "requirement": 4, "decision": 6, "parameter": 3, "defect": 8}
SECTIONS = {3: "Domain concepts", 4: "Functional requirements", 5: "Non-functional requirements",
            6: "Design decisions", 8: "Known defects", 10: "Obsolete", 11: "History"}


@dataclass(frozen=True)
class Item:
    id: str
    title: str
    spec_module: str
    kind: str
    section: int
    parent: str | None
    parts: dict[str, tuple[str, ...]]
    line: int = field(default=0, compare=False)

    def render(self) -> str:
        heading = "####" if self.kind == "case" else "###"
        return "\n".join((f"{heading} {self.id} · {self.title}", *(line for group in self.parts.values()
                                                                for line in group))).rstrip() + "\n"


@dataclass(frozen=True)
class Document:
    spec_module: str
    text: str
    items: tuple[Item, ...]
    obsolete: frozenset[str]
    diagnostics: tuple[Diagnostic, ...]


def spec_kind(item_id: str, level: int) -> str:
    suffix = item_id.rsplit("-", 1)[-1]
    return {"R": "requirement", "D": "decision", "P": "parameter"}.get(
        suffix[0], "case" if level == 4 else "defect"
    )


def parse(source: str, label: str, *, is_delta=False) -> Document:
    lines = source.splitlines()
    module = PurePosixPath(label).stem.removeprefix("delta_")
    initial = module
    section = 0
    parent = None
    diagnostics = []
    items = []
    retired = set()
    index = 0
    while index < len(lines):
        line = lines[index]
        loc = f"{label}:{index + 1}"
        if line.startswith("## "):
            heading = line[3:].strip()
            number = heading.split(".", 1)[0]
            section = int(number) if number.isdigit() else 0
            parent = None
            if is_delta and re.fullmatch(PREFIX, heading):
                module = heading
        elif section == 10 and (match := OBSOLETE.match(line)):
            retired.add(match[1])
        elif match := HEADING.match(line):
            level = len(match[1])
            kind = spec_kind(match[2], level)
            start = index + 1
            index += 1
            parts: dict[str, tuple[str, ...]] = {}
            key = ""
            while index < len(lines) and not lines[index].startswith("#"):
                value = lines[index]
                field_match = FIELD.match(value) or INTERNAL.match(value) or GWT.match(value)
                if field_match:
                    key = field_match[1]
                    if key in parts:
                        diagnostics.append(Diagnostic("duplicate-field", f"Duplicate field {key}", loc))
                        key = f"raw-{index}"
                    parts[key] = (value,)
                elif value.strip():
                    key = key or f"raw-{index}"
                    parts[key] = (*parts.get(key, ()), value)
                index += 1
            own_parent = parent if kind == "case" else None
            if kind == "requirement":
                parent = match[2]
            elif kind in {"decision", "parameter", "defect"}:
                parent = None
            item = Item(match[2], match[3], module, kind,
                        section or KINDS[kind], own_parent, parts, start)
            if is_delta and value_of(item, "Requirement"):
                item = replace(item, parent=value_of(item, "Requirement"))
            if not is_delta:
                diagnostics.extend(item_diagnostics(item, loc))
            items.append(item)
            continue
        elif line.startswith("### "):
            parent = None
        index += 1
    return Document(initial, source, tuple(items), frozenset(retired), tuple(diagnostics))


def value_of(item: Item, field: str) -> str:
    first = item.parts.get(field, ("",))[0]
    match = FIELD.match(first) or INTERNAL.match(first) or GWT.match(first)
    return (match[2] or "").strip() if match else ""


def item_diagnostics(item: Item, scope: str) -> list[Diagnostic]:
    checks = []
    if item.kind == "case":
        checks.extend((field, f"{item.id} requires {field}") for field in ("Type", "Given", "When", "Then", "Verification")
                      if not value_of(item, field))
        if not item.parent:
            checks.append(("parent", f"{item.id} must appear under a requirement"))
    elif item.kind == "requirement" and not value_of(item, "Statement"):
        checks.append(("statement", f"{item.id} requires Statement"))
    return [Diagnostic("incomplete-item", message, scope) for _, message in checks]


class Catalog:
    def __init__(self, documents: dict[str, Document]):
        self.documents = documents
        self.items: dict[str, Item] = {}
        self.retired = set().union(*(doc.obsolete for doc in documents.values()))
        self.diagnostics = []
        for doc in documents.values():
            self.diagnostics.extend(doc.diagnostics)
            for item in doc.items:
                if item.id in self.items or item.id in self.retired:
                    self.diagnostics.append(Diagnostic("duplicate-id", f"ID is already reserved: {item.id}", doc.spec_module))
                self.items.setdefault(item.id, item)

    @classmethod
    def read(cls, root: Path, sha: str | None = None):
        folder = root / "specs"
        names = git.children(root, sha, "specs") if sha else [
            path.relative_to(root).as_posix() for path in folder.glob("*.md")
        ]
        names = [name for name in sorted(names)
                 if PurePosixPath(name).parent.as_posix() == "specs"
                 and re.fullmatch(PREFIX, PurePosixPath(name).stem) and PurePosixPath(name).suffix == ".md"]
        contents = git.blobs(root, sha, names) if sha else {}
        documents = {}
        for name in names:
            content = contents[name] if sha else inside(root, name).read_bytes()
            documents[PurePosixPath(name).stem] = parse(content.decode(), name)
        return cls(documents)

    def require_valid(self):
        if self.diagnostics:
            raise Blocked("\n".join(f"{item.scope}: {item.message}" for item in self.diagnostics))


@dataclass(frozen=True)
class Effect:
    before: Item | None
    after: Item | None

    @property
    def id(self):
        return (self.after or self.before).id

    @property
    def operation(self):
        if self.before is None:
            return "new"
        if self.after is None:
            return "removed"
        if (self.before.spec_module, self.before.parent) != (self.after.spec_module, self.after.parent):
            return "moved"
        return "modified"


def effects(catalog: Catalog, deltas: list[Document]) -> dict[str, Effect]:
    planned: dict[str, Effect] = {}
    for document in deltas:
        if document.diagnostics:
            raise Invalid("\n".join(d.message for d in document.diagnostics))
        for patch in document.items:
            if patch.id in planned:
                raise Invalid(f"Delta repeats {patch.id}")
            previous = catalog.items.get(patch.id)
            mark = value_of(patch, "Delta")
            if mark == "new":
                if previous or patch.id in catalog.retired:
                    raise Blocked(f"ID is already reserved: {patch.id}")
            elif mark not in {"modified", "removed", "moved"} or not previous:
                raise Invalid(f"{patch.id}: invalid delta action {mark!r} for the current catalog")
            if previous and patch.kind != previous.kind:
                raise Invalid(f"{patch.id}: delta changes item kind")
            if mark == "removed":
                planned[patch.id] = Effect(previous, None)
                continue
            meta = DELTA_FIELDS | ({"Reason"} if patch.kind != "decision" else set())
            base_fields = previous.parts if previous else {}
            fields = {**base_fields, **{key: value for key, value in patch.parts.items() if key not in meta}}
            destination = value_of(patch, "Destination")
            if mark == "moved":
                if value_of(patch, "Origin") != previous.spec_module or not re.fullmatch(PREFIX, destination):
                    raise Invalid(f"{patch.id}: move requires its original and destination module")
            else:
                destination = previous.spec_module if previous else patch.spec_module
            parent = value_of(patch, "Requirement") or (previous.parent if previous else patch.parent)
            section = 5 if value_of(patch, "Kind") == "Non-functional" else (
                previous.section if previous else patch.section
            )
            after = replace(patch, spec_module=destination, parent=parent, section=section, parts=fields)
            planned[patch.id] = Effect(previous, after)

    for item in catalog.items.values():
        if item.kind != "case":
            continue
        parent = planned.get(item.parent)
        child = planned.get(item.id)
        if not parent or (child and child.after and child.after.parent != item.parent):
            continue
        if parent.after is None:
            if child and child.after:
                raise Blocked(f"{item.id} changes while its requirement {item.parent} is removed")
            planned[item.id] = Effect(item, None)
        elif parent.operation == "moved" and child is None:
            planned[item.id] = Effect(item, replace(item, spec_module=parent.after.spec_module, section=parent.after.section))

    for item_id, effect in list(planned.items()):
        item = effect.after
        if not item:
            continue
        if item.parent:
            parent = planned[item.parent].after if item.parent in planned else catalog.items.get(item.parent)
            if not parent or parent.kind != "requirement":
                raise Blocked(f"{item_id}: requirement {item.parent} does not exist after the delta")
            if effect.operation == "moved" and parent.spec_module != item.spec_module:
                raise Blocked(f"{item_id}: destination requirement is outside {item.spec_module}")
            item = replace(item, spec_module=parent.spec_module, section=parent.section)
            planned[item_id] = Effect(effect.before, item)
        diagnostics = item_diagnostics(item, item_id)
        if diagnostics:
            raise Blocked("\n".join(d.message for d in diagnostics))
    return planned


def _insert(source: str, item: Item, prefix: str) -> str:
    found = parse(source, f"{prefix}.md")
    lines = source.splitlines(keepends=True)
    if item.kind == "case":
        parent = next((entry for entry in found.items if entry.id == item.parent), None)
        if parent is None:
            raise Invalid(f"Missing destination requirement {item.parent}")
        position = next((index for index in range(parent.line, len(lines)) if re.match(r"^#{1,3} ", lines[index])), len(lines))
    else:
        section = next((i for i, line in enumerate(lines) if line.startswith(f"## {item.section}. ")), None)
        if section is None:
            position = next((i for i, line in enumerate(lines) if (m := re.match(r"^## (\d+)\.", line))
                             and int(m[1]) > item.section), len(lines))
            lines.insert(position, f"\n## {item.section}. {SECTIONS[item.section]}\n\n")
            position += 1
        else:
            position = next((i for i in range(section + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    lines.insert(position, "\n" + item.render() + "\n")
    return "".join(lines)


def _append_section(text: str, number: int, entry: str, *, initial="") -> str:
    pattern = rf"^## {number}\. [^\n]+\n"
    section = re.search(pattern, text, re.MULTILINE)
    if section is None:
        later = next((m for m in re.finditer(r"^## (\d+)\.", text, re.MULTILINE)
                      if int(m[1]) > number), None)
        offset = later.start() if later else len(text)
        return text[:offset] + f"\n## {number}. {SECTIONS[number]}\n\n{initial}{entry}\n\n" + text[offset:]
    following = re.search(r"^## ", text[section.end():], re.MULTILINE)
    stop = section.end() + following.start() if following else len(text)
    return text[:stop].rstrip() + f"\n{entry}\n\n" + text[stop:]


def materialize(catalog: Catalog, changes: dict[str, Effect], release: str) -> dict[str, str]:
    touched = {item.spec_module for e in changes.values() for item in (e.before, e.after) if item}
    out = {}
    for module in sorted(touched):
        doc = catalog.documents.get(module)
        source = doc.text if doc else f"# {module} — {module}\n"
        lines = source.splitlines(keepends=True)
        for previous in reversed(doc.items if doc else ()):
            effect = changes.get(previous.id)
            if not effect:
                continue
            after = effect.after
            if effect.operation == "modified":
                lines[previous.line - 1:_end(lines, previous.line)] = [after.render() + "\n"]
            else:
                del lines[previous.line - 1:_end(lines, previous.line)]
        source = "".join(lines)
        arrivals = [e.after for e in changes.values() if e.after and e.after.spec_module == module and e.operation != "modified"]
        for item in sorted(arrivals, key=lambda x: (x.kind == "case", x.section, x.id)):
            source = _insert(source, item, module)
        for e in changes.values():
            if e.before and not e.after and e.before.spec_module == module:
                source = _append_section(source, 10, f"- {e.id} · {e.before.title} · obsolete {release}")
        ids = sorted(e.id for e in changes.values() if any(item and item.spec_module == module for item in (e.before, e.after)))
        source = _append_section(source, 11, f"| {release} | {release} | Delivery | {', '.join(ids)} |",
                                 initial="| Date | Source | Change | IDs |\n| --- | --- | --- | --- |\n")
        out[f"specs/{module}.md"] = source.rstrip() + "\n"
    return out


def _end(lines: list[str], position: int) -> int:
    return next((i for i in range(position, len(lines)) if lines[i].startswith("#")), len(lines))
