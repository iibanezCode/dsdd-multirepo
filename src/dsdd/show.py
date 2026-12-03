"""Read the selected model sections, module index, or catalog items."""

from pathlib import Path
import argparse
import json
import re
import sys

from . import git, proposals, workspace
from .catalog import Catalog, parse
from .errors import DSDDError, Invalid
from .storage import Store

MODEL = Path(__file__).resolve().parents[2] / "reference" / "data-model.md"
SECTION = re.compile(r"^(#{2,6}) (\d+(?:\.\d+)*)\.?\s+([^\n]+)$", re.MULTILINE)


def _sections(source: str):
    matches = list(SECTION.finditer(source))
    return {match[2]: (match[3], source[match.start():next(
        (following.start() for following in matches[index + 1:] if len(following[1]) <= len(match[1])),
        len(source)
    )].rstrip()) for index, match in enumerate(matches)}


def model(sections: list[str], *, index: bool):
    available = _sections(MODEL.read_text())
    if index:
        return [{"section": number, "title": title} for number, (title, _) in available.items()]
    if not sections:
        raise Invalid("Select model section numbers or use --model --list")
    missing = [section for section in sections if section not in available]
    if missing:
        raise Invalid("Unknown model sections: " + ", ".join(missing))
    return [{"section": section, "text": available[section][1]} for section in sections]


def _snapshot(args):
    if args.file:
        if args.proposal or args.at:
            raise Invalid("A draft snapshot already fixes the source")
        document = parse(args.file.read_text(), args.file.name)
        return Catalog({document.spec_module: document}), None, None
    explicit = args.root
    if explicit and not args.proposal:
        root = explicit.resolve()
        root = root.parent if root.name == "product.yaml" else root
        return Catalog.read(root, git.resolve(root, args.at) if args.at else None), None, None
    product = workspace.discover(Path.cwd(), Store(args.state_dir), explicit=explicit)
    if args.proposal:
        proposal = proposals.frozen(product, args.proposal, at=git.resolve(product.root, args.at) if args.at else None)
        return Catalog.read(product.root, proposal.base), product, proposal
    return Catalog.read(product.root, git.resolve(product.root, args.at) if args.at else None), product, None


def catalog_query(args):
    catalog, product, proposal = _snapshot(args)
    changes = proposal.changes if proposal and not args.base else {}
    selected = args.items.copy()
    task = args.task
    if not task and proposal and selected and re.fullmatch(proposals.TASK, selected[0]):
        task = selected.pop(0)
    if task or args.repo:
        if not proposal:
            raise Invalid("Task and repo filters require a proposal")
        if args.repo:
            product.resolve_repo(args.repo)
        if task and not any(key[0] == task for key in proposal.tasks):
            raise Invalid(f"Unknown task {task}")
        scope = {
            case for key, definition in proposal.tasks.items()
            if (not task or key[0] == task) and (not args.repo or args.repo == definition["repo"])
            for case in definition.get("cases", [])
        }
        if task and args.repo and (task, args.repo) not in proposal.tasks:
            raise Invalid(f"{task} does not apply to {args.repo}")
        scope.update(item.parent for key, change in changes.items() if key in scope
                     for item in (change.after or change.before,) if item.parent)
    else:
        scope = None
    visible = dict(catalog.items)
    if changes:
        visible.update({key: value.after or value.before for key, value in changes.items()})
    if not selected:
        return [{
            "id": item.id, "title": item.title, "spec_module": item.spec_module, "line": item.line,
            **({"change": changes[item.id].operation} if item.id in changes else {}),
        } for item in visible.values()
           if (scope is None or item.id in scope) and (not changes or item.id in changes or scope is not None)]
    output = []
    literals = {}
    if args.literal:
        if not proposal:
            raise Invalid("Literal deltas require a proposal and selected IDs")
        for path, content in proposal.deltas.items():
            literals.update({item.id: item for item in parse(content.decode(), path, is_delta=True).items})
    for key in selected:
        if key in catalog.documents or (args.file and key == "index"):
            module = next(iter(catalog.documents)) if key == "index" else key
            output.extend({"id": item.id, "title": item.title, "line": item.line}
                          for item in visible.values()
                          if item.spec_module == module and (scope is None or item.id in scope))
            continue
        if ":" in key:
            module, _, number = key.partition(":")
            document = catalog.documents.get(module)
            section = _sections(document.text).get(number) if document else None
            if section is None or scope is not None or args.literal:
                raise Invalid(f"Unknown or unavailable catalog section {key}")
            output.append({"section": key, "text": section[1]})
            continue
        if scope is not None and key not in scope:
            raise Invalid(f"{key} is outside the selected task scope")
        if key in catalog.retired and key not in changes:
            output.append({"id": key, "state": "retired"})
            continue
        item = literals.get(key) if args.literal else visible.get(key)
        if item is None:
            raise Invalid(f"Unknown ID {key}")
        change = changes.get(key)
        output.append({
            "id": key, "spec_module": item.spec_module, "line": item.line,
            "text": None if change and change.after is None and not args.literal else item.render(),
            **({"revision": proposal.revision} if proposal else {}),
            **({"change": change.operation} if change else {}),
            **({"diagnostics": [d.message for d in catalog.diagnostics if key in d.message]}),
        })
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(prog="show.py", description=__doc__)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--state-dir", type=Path)
    parser.add_argument("--file", type=Path, help="read a staged draft snapshot")
    parser.add_argument("--at", help="read a fixed docs commit")
    parser.add_argument("--model", nargs="*", metavar="SECTION")
    parser.add_argument("--list", action="store_true", help="list model sections")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--propose", "--proposal", dest="proposal")
    parser.add_argument("--task")
    parser.add_argument("--repo")
    parser.add_argument("--base", action="store_true")
    parser.add_argument("--literal", action="store_true")
    parser.add_argument("items", nargs="*")
    args = parser.parse_intermixed_args(argv)
    try:
        if args.list and args.model is None:
            raise Invalid("Use --model --list")
        result = model(args.model, index=args.list) if args.model is not None else catalog_query(args)
    except (DSDDError, OSError, UnicodeError) as error:
        print(str(error), file=sys.stderr)
        return getattr(error, "exit_code", 4)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        for item in result:
            if "text" in item and item["text"]:
                print(item["text"].rstrip())
                for diagnostic in item.get("diagnostics", []):
                    print(diagnostic)
            elif "title" in item:
                label = item.get("id") or item["section"]
                suffix = f"  ({item['change']})" if "change" in item else ""
                print(f"{label}  {item['title']}{suffix}")
            else:
                print(f"{item['id']}: {item.get('change', item.get('state', 'pending'))}")
    return 0
