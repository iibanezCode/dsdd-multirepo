"""Command-line entry point for the standalone harness."""

from pathlib import Path
import argparse
import json
import sys

from . import agents, deliver, git, onboarding, proposals, queries, specs, tasks, workspace
from .errors import Blocked, DSDDError, Invalid
from .storage import Store, digest, now, sequence, suite_resource_lock, yaml_data


def _parser():
    parser = argparse.ArgumentParser(prog="workflow.py", description=__doc__)
    parser.add_argument("--root", type=Path, help="directory containing product.yaml")
    parser.add_argument("--state-dir", type=Path, help="local operation state directory")
    parser.add_argument("--json", action="store_true", help="structured output")
    commands = parser.add_subparsers(dest="command", required=True)

    setup = commands.add_parser("setup", help="audit or register a product")
    setup.add_argument("--manifest", type=Path)
    setup.add_argument("--confirm", action="store_true")
    setup.add_argument("--update", action="store_true")
    setup.add_argument("--preview-update", action="store_true")
    setup.add_argument("--expected", help="specs SHA confirmed for a manifest update")
    setup.add_argument("--update-token", help="confirmation token from manifest update preview")
    setup.add_argument("--run-suites", action="store_true")

    catalog = commands.add_parser("specs", help="inventory or verify an existing behavior module")
    catalog.add_argument("spec_module", nargs="?")
    catalog.add_argument("--file", type=Path)
    catalog.add_argument("--name")
    catalog.add_argument("--points", type=Path)
    catalog.add_argument("--map", type=Path, help="confirmed entry point references for the selected module")
    catalog.add_argument("--reference", type=Path, action="append", default=[], help="relevant reference excerpt")
    catalog.add_argument("--close", action="store_true")

    for name in ("propose", "review"):
        command = commands.add_parser(name, help="draft and freeze a proposal" if name == "propose" else "revise a frozen proposal")
        command.add_argument("proposal")
        command.add_argument("--file", type=Path)
        command.add_argument("--delta", type=Path, action="append", default=[])
        command.add_argument("--objective")
        command.add_argument("--freeze", action="store_true")
        command.add_argument("--reason")

    for name in ("plan", "implement", "finding", "integrate"):
        command = commands.add_parser(name)
        command.add_argument("proposal")
        command.add_argument("task")
        command.add_argument("repo")
        if name == "plan":
            command.add_argument("--file", type=Path)
            command.add_argument("--close", action="store_true")
        if name == "implement":
            command.add_argument("--retry", action="store_true")
            command.add_argument("--new-verification", action="store_true")
            command.add_argument("--phase")
        if name == "integrate":
            command.add_argument("--approve")
            command.add_argument("--auto", action="store_true")
        if name == "finding":
            command.add_argument("--summary", required=True)
            command.add_argument("--evidence", required=True)
            command.add_argument("--blocking", action="store_true")
            command.add_argument("--phase")
            command.add_argument("--affected", action="append", default=[], metavar="TASK=REPO")

    release = commands.add_parser("deliver")
    release.add_argument("release")
    release.add_argument("--propose", dest="proposals", action="append", required=True)
    release.add_argument("--candidate", action="append", default=[], metavar="REPO=SHA")
    release.add_argument("--preview", action="store_true")
    release.add_argument("--confirm", help="confirm the selection token returned by preview")
    release.add_argument("--confirm-close", help="confirm the presented final results token")
    release.add_argument("--retry", action="store_true", help="explicitly retry current suite attempts")
    release.add_argument("--manual", type=Path)
    release.add_argument("--exceptions", type=Path)

    for name in ("status", "validate"):
        query = commands.add_parser(name)
        query.add_argument("--proposal")
        query.add_argument("--task")
        query.add_argument("--repo")
        if name == "status":
            query.add_argument("--next", action="store_true")

    snapshot_parser = commands.add_parser("snapshot", help="read an experimental progress snapshot")
    snapshot_parser.add_argument("--attempts", type=int, default=3, choices=range(1,11))
    snapshot_parser.add_argument("--budget", type=int, default=30, choices=range(1,601))

    resume = commands.add_parser("resume")
    resume.add_argument("operation")
    resume.add_argument("--answer")
    resume.add_argument("--result", type=Path)
    resume.add_argument("--retry", action="store_true")
    resume.add_argument("--manual", type=Path)
    return parser


def _options(args: list[str]) -> list[str]:
    front = []
    rest = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--json" or arg.startswith(("--root=", "--state-dir=")):
            front.append(arg)
        elif arg in {"--root", "--state-dir"} and index + 1 < len(args):
            front.extend(args[index:index + 2])
            index += 1
        else:
            rest.append(arg)
        index += 1
    if rest[:2] == ["propose", "review"]:
        rest[:2] = ["review"]
    return front + rest


def _pairs(values):
    out = {}
    for value in values:
        key, separator, entry = value.partition("=")
        if not key or not separator or not entry or key in out:
            raise Invalid(f"Expected a unique NAME=VALUE pair: {value}")
        out[key] = entry
    return out


def _list(path, key):
    if path is None:
        return []
    entries = sequence(yaml_data(path.read_bytes(), str(path)).get(key), key)
    if any(not isinstance(value, dict) for value in entries):
        raise Invalid(f"{key}: expected entry mappings")
    return entries


def _operation_task(args) -> str | None:
    if args.command not in {"plan", "implement", "finding", "integrate"}:
        return None
    values = [getattr(args, name, None) for name in ("proposal", "task", "repo")]
    if any(value is None for value in values):
        return None
    return "/".join(map(str, values))


def _supersede(store: Store, parser, root: Path, operation: str, task: str) -> None:
    """Retire unfinished attempts for the same task so only the newest stays active."""
    for path in (store.path / "operations").glob("*.json"):
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            continue
        if (not isinstance(old, dict) or old.get("id") in {None, operation}
                or old.get("product") != str(root.resolve())
                or old.get("state") not in {"blocked", "waiting-role", "interrupted"}):
            continue
        args = old.get("args")
        if not isinstance(args, list) or not all(isinstance(value, str) for value in args):
            continue
        try:
            parsed = parser.parse_args(args)
        except SystemExit:
            continue
        if _operation_task(parsed) != task:
            continue
        old.update(state="superseded", superseded_by=operation, superseded_at=now())
        store.write(f"operations/{old['id']}.json", old)


def _read_only(args):
    return (args.command in {"status", "validate", "snapshot"}
            or args.command == "setup" and (not args.manifest or args.preview_update)
            or args.command == "specs" and not args.spec_module
            or args.command == "integrate" and not args.approve and not args.auto
            or args.command == "deliver" and args.preview)


def _dispatch(args, product, cwd, store, operation):
    def path(source):
        return (cwd / source).resolve() if source is not None else None

    command = args.command
    if command == "snapshot":
        from . import snapshot
        return snapshot.run(product, store, attempts=args.attempts, budget=args.budget)
    if command == "setup":
        location = path(args.root) or cwd
        if not args.manifest:
            return onboarding.audit(location)
        if args.preview_update:
            return onboarding.preview_update(location, path(args.manifest), store)
        return onboarding.setup(location, path(args.manifest), store, args.confirm,
                                run_suites=args.run_suites, update=args.update, expected=args.expected,
                                update_token=args.update_token,
                                operation_id=operation["id"] if operation else None)
    if command == "specs":
        return specs.run(product, store, operation, args.spec_module, source=path(args.file), name=args.name,
                         points_file=path(args.points), close=args.close,
                         map_file=path(args.map), references=[path(value) for value in args.reference])
    if command in {"propose", "review"}:
        return proposals.compose(product, store, operation, args.proposal, file=path(args.file),
                                 paths=[path(value) for value in args.delta], objective=args.objective,
                                 freeze=args.freeze, review=command == "review",
                                 reason=args.reason)
    if command in {"plan", "implement", "finding"}:
        repository = product.resolve_repo(args.repo)
        shared_task = f"task/{git.common(repository.path)}/{args.proposal}/{args.task}"
        with store.lock(f"{product.key}/task/{args.proposal}/{args.task}/{args.repo}", wait=False), \
                suite_resource_lock(shared_task):
            if command == "plan":
                return tasks.plan(product, store, operation, args.proposal, args.task, args.repo,
                                  file=path(args.file), close=args.close)
            if command == "implement":
                return tasks.implement(product, store, operation, args.proposal, args.task, args.repo,
                                       retry=args.retry, selected_phase=args.phase,
                                       new_verification=args.new_verification)
            return tasks.finding(product, store, args.proposal, args.task, args.repo, summary=args.summary,
                                 evidence=args.evidence, blocking=args.blocking, affected=list(_pairs(args.affected).items()),
                                 phase=args.phase)
    if command == "integrate":
        return tasks.integrate(product, store, args.proposal, args.task, args.repo, args.approve,
                               auto=args.auto)
    if command == "deliver":
        return deliver.deliver(product, store, args.release, args.proposals, requested=_pairs(args.candidate),
                               preview=args.preview, retry=args.retry, manual=_list(path(args.manual), "manual"),
                               exceptions=_list(path(args.exceptions), "exceptions"), confirmation=args.confirm,
                               close_confirmation=args.confirm_close)
    if command == "status":
        return queries.status(product, store, args.proposal, args.task, args.repo, next_only=args.next)
    if command == "validate":
        return queries.validate(product, store, args.proposal, args.task, args.repo)
    raise Invalid(f"Unknown operation: {command}")


def _run(parser, args, argv, store):
    cwd = Path.cwd()
    if args.command == "snapshot":
        try:
            product = workspace.discover(cwd, store, explicit=args.root)
            workspace.require_external_state(product, store)
            return _dispatch(args, product, cwd, store, None)
        except (DSDDError, OSError, UnicodeError):
            raise
        except Exception as error:
            return {"error": f"internal error: {error}", "exit_code": 4}
    if args.command == "resume":
        record = store.operation(args.operation)
        if record["state"] == "superseded":
            raise Blocked(f"Operation {record['id']} was superseded by "
                          f"{record.get('superseded_by') or 'a newer operation'}")
        if record["state"] == "complete":
            return {**record["result"], "operation": record["id"]}
        resumed = parser.parse_args(record["args"])
        cwd = Path(record["cwd"])
        product = (workspace.discover(cwd, store, explicit=Path(record["product"]))
                   if record["product"] and resumed.command != "setup" else None)
        if product:
            workspace.require_external_state(product, store)
        with store.lock(f"operation/{record['id']}", wait=False):
            record = store.operation(record["id"])
            if record["state"] == "complete":
                return {**record["result"], "operation": record["id"]}
            if args.result is not None:
                if args.answer is not None:
                    raise Invalid("Submit a skill result or an answer separately")
                agents.submit(store, record, args.result.resolve())
            if args.answer is not None:
                pending = record.get("pending")
                if not pending or not args.answer.strip():
                    raise Invalid("There is no question to answer or the answer is empty")
                record["answers"].setdefault(pending["fingerprint"], {})[pending["id"]] = args.answer
                record["steps"].pop(pending["role"], None)
                record.pop("pending", None)
                store.save_operation(record)
            if args.retry and resumed.command in {"implement", "deliver"}:
                resumed.retry = True
            if args.manual is not None:
                if resumed.command != "deliver":
                    raise Invalid("Manual results apply only to delivery")
                resumed.manual = args.manual.resolve()
            return _operation(resumed, product, cwd, store, record)
    product = None if args.command == "setup" else workspace.discover(cwd, store, explicit=args.root)
    if product:
        workspace.require_external_state(product, store)
    if _read_only(args):
        return _dispatch(args, product, cwd, store, None)
    root = product.root if product else (cwd / args.root).resolve() if args.root else cwd
    with store.lock(f"{digest(str(root))[:24]}/ops-registry"):
        task = _operation_task(args)
        operation = store.start(args.command, argv, cwd, root, task=task)
        if task:
            _supersede(store, parser, root, operation, task)
    with store.lock(f"operation/{operation}", wait=False):
        return _operation(args, product, cwd, store, store.operation(operation))


def _operation(args, product, cwd, store, record):
    record["state"] = "running"
    store.save_operation(record)
    try:
        result = _dispatch(args, product, cwd, store, record)
    except KeyboardInterrupt:
        record.update(state="interrupted", blocker="Operation interrupted")
        store.save_operation(record)
        return {"state": "blocked", "error": "Operation interrupted", "operation": record["id"]}
    except agents.ReviewRequired as error:
        record.update(state="waiting-role", blocker=str(error))
        store.save_operation(record)
        return {"state": "waiting-role", "operation": record["id"], "request": error.request}
    except (DSDDError, OSError, UnicodeError) as error:
        record.update(state="blocked", blocker=str(error))
        store.save_operation(record)
        return {"state": "blocked", "error": str(error), "operation": record["id"],
                "pending": record.get("pending"), "exit_code": getattr(error, "exit_code", 4)}
    if result.get("state") == "blocked":
        record.update(state="blocked", blocker="; ".join(result.get("blockers", [])))
    else:
        record.pop("pending", None)
        record.pop("blocker", None)
        record.update(state="complete", result=result)
    store.save_operation(record)
    return {**result, "operation": record["id"]}


def _print(result, command, structured):
    if command == "snapshot":
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return
    if structured:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return
    if result.get("error"):
        print(result["error"], file=sys.stderr)
        if result.get("operation"):
            print(f"Resume with workflow.py resume {result['operation']}", file=sys.stderr)
        return
    if "recommended" in result and "tasks" in result:
        print(f"Product: {result['product']}")
        harness = result.get("harness") or {}
        recorded, executed = harness.get("recorded"), harness.get("executed")
        if recorded and executed and recorded.get("version") != executed.get("version"):
            print(f"Harness: recorded {recorded.get('version')}, running {executed.get('version')} (informational)")
        if executed and executed.get("local_changes"):
            print("Harness: local unpublished changes (informational)")
        for row in result["tasks"]:
            print(f"{row['proposal']}/{row['task']}/{row['repo']}: {row['state']}")
            for blocker in row["blockers"]:
                print(f"  {blocker['actor']}: {blocker['message']}")
        for name, module in result["spec_modules"].items():
            print(f"Module {name}: {module['state']}")
        if result["recommended"]:
            print(f"Next: {result['recommended']['command']} ({result['recommended']['reason']})")
        for item in result["operations"]:
            print(f"{item['state']}: {item['action']['command']}")
    elif "matrix" in result:
        print(f"Delivery {result['release']}: {result['state']}")
        for name, sha in result["candidates"].items():
            print(f"  {name} {sha}")
        for message in result["blockers"]:
            print(f"  {message}")
        for point in result["matrix"]:
            if point["mode"] == "manual" and point["status"] == "pending":
                print(f"  {point['case']}/{point['point']} ({point['platform']}): {point['steps']}")
                print(f"    Expected: {point['expected']}")
        if result.get("issues"):
            print(f"Issues: {result['issues']}")
        if result.get("operation") and result["state"] == "blocked":
            print(f"Resume with workflow.py resume {result['operation']}")
    elif "text" in result:
        print(result["text"], end="" if result["text"].endswith("\n") else "\n")
        for item in result.get("diagnostics", []):
            print(f"{item['scope']}: {item['message']}")
    else:
        print(json.dumps(result, indent=2, ensure_ascii=False))


def main(argv=None):
    raw = _options(list(sys.argv[1:] if argv is None else argv))
    parser = _parser()
    args = parser.parse_args(raw)
    store = Store(args.state_dir)
    try:
        result = _run(parser, args, raw, store)
    except (DSDDError, OSError, UnicodeError) as error:
        result = {"error": str(error), "exit_code": getattr(error, "exit_code", 4)}
    _print(result, args.command, args.json)
    if "exit_code" in result:
        return result["exit_code"]
    if result.get("state") in {"blocked", "approval-required", "waiting-role"}:
        return 3
    return 0 if result.get("valid", True) else 2


if __name__ == "__main__":
    sys.exit(main())
