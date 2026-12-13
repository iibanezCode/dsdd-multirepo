"""Command-line entry point for the standalone harness."""

from contextlib import contextmanager, redirect_stderr
from io import StringIO
from datetime import datetime, timedelta, timezone
from pathlib import Path
import argparse
import json
import signal
import sys
import threading
import traceback

from . import agents, deliver, git, onboarding, ops, proposals, queries, specs, tasks, workspace
from .errors import Blocked, DSDDError, Invalid
from .storage import Store, digest, now, sequence, suite_resource_lock, yaml_data


def _parser():
    parser = argparse.ArgumentParser(description=__doc__)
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
            command.add_argument("--full-suite", action="store_true")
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

    ops_parser = commands.add_parser("ops", help="list, cancel, archive or restore saved operations")
    ops_parser.add_argument("--cancel", metavar="ID", help="retire one unfinished operation (marked superseded by manual)")
    ops_parser.add_argument("--prune", action="store_true",
                            help="plan moving dead operations to operations-archive (dry run unless --yes)")
    ops_parser.add_argument("--restore", metavar="ID", help="move an archived operation back")
    ops_parser.add_argument("--yes", action="store_true", help="apply --prune")
    ops_parser.add_argument("--force", action="store_true", help="also retire operations with an outstanding skill request")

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


TASK_COMMANDS = {"plan", "implement", "finding", "integrate"}
# A waiting-role record whose skill request is younger than this is a subagent
# still working; a newer operation must not retire it.
PENDING_ROLE_GRACE_MINUTES = 30


def _operation_task(args) -> str | None:
    if args.command not in TASK_COMMANDS:
        return None
    values = [getattr(args, name, None) for name in ("proposal", "task", "repo")]
    if any(value is None for value in values):
        return None
    return "/".join(map(str, values))


def _supersede_key(args) -> str | None:
    """Identity of the work an operation does; a newer one retires older unfinished ones."""
    task = _operation_task(args)
    if task:
        return task
    if args.command == "deliver":
        return f"deliver/{args.release}"
    if args.command in {"propose", "review"}:
        return f"{args.command}/{args.proposal}"
    if args.command == "specs" and args.spec_module:
        return f"specs/{args.spec_module}"
    return None


def _old_key(parser, old: dict) -> str | None:
    key = old.get("supersede_key") or old.get("task")
    if isinstance(key, str) and key:
        return key
    args = old.get("args")
    if not isinstance(args, list) or not all(isinstance(value, str) for value in args):
        return None
    try:
        with redirect_stderr(StringIO()):
            return _supersede_key(parser.parse_args(args))
    except SystemExit:
        return None


def _live_request(old: dict) -> bool:
    if not old.get("pending_role"):
        return False
    try:
        updated = datetime.fromisoformat(str(old["updated"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return True
    if updated.utcoffset() is None:
        return True
    return datetime.now(timezone.utc) - updated < timedelta(minutes=PENDING_ROLE_GRACE_MINUTES)


def _supersede(store: Store, parser, root: Path, operation: str, key: str) -> None:
    """Retire unfinished attempts for the same work so only the newest stays active."""
    for path in (store.path / "operations").glob("*.json"):
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            continue
        if (not isinstance(old, dict) or old.get("id") in {None, operation}
                or old.get("product") != str(root.resolve())):
            continue
        state = old.get("state")
        if state == "running":
            if not store.orphaned(old):
                continue
        elif state not in {"blocked", "waiting-role", "interrupted"}:
            continue
        if _live_request(old) or _old_key(parser, old) != key:
            continue
        old.update(state="superseded", superseded_by=operation, superseded_at=now())
        store.write(f"operations/{old['id']}.json", old)


_SIGNALS = tuple(getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name))


def _main_thread() -> bool:
    return threading.current_thread() is threading.main_thread()


@contextmanager
def _interruptible():
    """Map SIGTERM/SIGHUP to KeyboardInterrupt so cleanup runs where it already exists.

    The handler writes nothing. After the first signal the default action is
    restored so that a second one terminates the process.
    """
    if not _main_thread():
        yield
        return

    def handler(number, frame):
        for name in _SIGNALS:
            signal.signal(name, signal.SIG_DFL)
        raise KeyboardInterrupt

    previous = {name: signal.signal(name, handler) for name in _SIGNALS}
    try:
        yield
    finally:
        for name, old in previous.items():
            signal.signal(name, old)


def _save(store: Store, record: dict) -> None:
    """Persist an operation record with termination signals held back."""
    if not _main_thread():
        store.save_operation(record)
        return
    previous = signal.pthread_sigmask(signal.SIG_BLOCK, _SIGNALS)
    try:
        store.save_operation(record)
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, previous)


def _settle(store: Store, record: dict, state: str, message: str, *, detail=None) -> dict:
    """Best-effort fallback record: never raises, never keeps a result."""
    fresh = None
    try:
        fresh = store.read(f"operations/{record['id']}.json")
    except Exception:
        pass
    if isinstance(fresh, dict) and fresh.get("state") == "complete" and "result" in fresh:
        return {**fresh["result"], "operation": record["id"]}
    base = dict(record)
    base.pop("result", None)
    base.update(state=state, blocker=message, **({"error": message, "traceback": detail} if detail else {}))
    try:
        _save(store, base)
    except Exception:
        try:
            if isinstance(fresh, dict):
                fresh.pop("result", None)
                fresh.update(state=state, blocker=message)
                _save(store, fresh)
        except Exception:
            pass
    return {"state": "blocked", "error": message, "operation": record["id"],
            **({"exit_code": 4} if detail else {})}


def _read_only(args):
    return (args.command in {"status", "validate", "snapshot", "ops"}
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
                                       new_verification=args.new_verification, full_suite=args.full_suite)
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
        with git.ref_snapshot():
            return queries.status(product, store, args.proposal, args.task, args.repo, next_only=args.next)
    if command == "validate":
        return queries.validate(product, store, args.proposal, args.task, args.repo)
    raise Invalid(f"Unknown operation: {command}")


def _resume(parser, args, store):
    record = store.operation(args.operation)
    if record["state"] == "superseded":
        raise Blocked(_superseded_message(store, record))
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


def _superseded_message(store: Store, record: dict) -> str:
    successor = record.get("superseded_by")
    if successor == "manual":
        return f"Operation {record['id']} was cancelled manually (superseded_by manual)"
    # Follow the chain to the newest operation that replaced it.
    seen = {record["id"]}
    state = None
    while isinstance(successor, str) and successor not in seen:
        seen.add(successor)
        try:
            newer = store.operation(successor)
        except (DSDDError, OSError):
            break
        state = newer.get("state")
        if state != "superseded" or not newer.get("superseded_by"):
            break
        successor = newer["superseded_by"]
    if not isinstance(successor, str) or not successor:
        return f"Operation {record['id']} was superseded by a newer operation"
    detail = f" ({state})" if state else ""
    hint = f"; use workflow.py resume {successor}" if state in {"blocked", "waiting-role", "interrupted", "running"} else ""
    return f"Operation {record['id']} was superseded by {successor}{detail}{hint}"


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
    if args.command == "ops":
        product = workspace.discover(cwd, store, explicit=args.root)
        workspace.require_external_state(product, store)
        return ops.run(product, store, cancel_id=args.cancel, prune_flag=args.prune, restore_id=args.restore,
                       yes=args.yes, force=args.force)
    if args.command == "resume":
        with _interruptible():
            return _resume(parser, args, store)
    product = None if args.command == "setup" else workspace.discover(cwd, store, explicit=args.root)
    if product:
        workspace.require_external_state(product, store)
    if _read_only(args):
        return _dispatch(args, product, cwd, store, None)
    root = product.root if product else (cwd / args.root).resolve() if args.root else cwd
    with _interruptible():
        return _start(parser, args, argv, store, product, cwd, root)


def _start(parser, args, argv, store, product, cwd, root):
    operation = None
    try:
        with store.lock(f"{digest(str(root))[:24]}/ops-registry"):
            key = _supersede_key(args)
            operation = store.start(args.command, argv, cwd, root, task=_operation_task(args),
                                    supersede_key=key)
            if key:
                _supersede(store, parser, root, operation, key)
        with store.lock(f"operation/{operation}", wait=False):
            return _operation(args, product, cwd, store, store.operation(operation))
    except (KeyboardInterrupt, Exception) as error:
        if operation is None:
            raise
        # Anything that escaped after the record exists would leave it `running` for ever.
        record = {"id": operation}
        try:
            record = store.operation(operation)
        except Exception:
            pass
        if isinstance(error, KeyboardInterrupt):
            return _settle(store, record, "interrupted", "Operation interrupted")
        if isinstance(error, DSDDError):
            return {**_settle(store, record, "blocked", str(error)), "exit_code": error.exit_code}
        return _settle(store, record, "blocked", f"internal error: {error}", detail=traceback.format_exc())


def _operation(args, product, cwd, store, record):
    try:
        record["state"] = "running"
        _save(store, record)
        try:
            result = _dispatch(args, product, cwd, store, record)
        except KeyboardInterrupt:
            record.update(state="interrupted", blocker="Operation interrupted")
            _save(store, record)
            return {"state": "blocked", "error": "Operation interrupted", "operation": record["id"]}
        except agents.ReviewRequired as error:
            record.update(state="waiting-role", blocker=str(error))
            _save(store, record)
            return {"state": "waiting-role", "operation": record["id"], "request": error.request}
        except (DSDDError, OSError, UnicodeError) as error:
            record.update(state="blocked", blocker=str(error))
            _save(store, record)
            return {"state": "blocked", "error": str(error), "operation": record["id"],
                    "pending": record.get("pending"), "exit_code": getattr(error, "exit_code", 4)}
        except Exception as error:
            message = f"internal error: {error}"
            record.update(state="blocked", blocker=message, error=f"{type(error).__name__}: {error}",
                          traceback=traceback.format_exc())
            _save(store, record)
            return {"state": "blocked", "error": message, "operation": record["id"],
                    "pending": record.get("pending"), "exit_code": 4}
        if result.get("state") == "blocked":
            record.update(state="blocked", blocker="; ".join(result.get("blockers", [])))
        else:
            record.pop("pending", None)
            record.pop("blocker", None)
            record.update(state="complete", result=result)
        _save(store, record)
        return {**result, "operation": record["id"]}
    except KeyboardInterrupt:
        # Signal landed outside the dispatch (while saving); a completed record is kept.
        return _settle(store, record, "interrupted", "Operation interrupted")
    except Exception as error:
        return _settle(store, record, "blocked", f"internal error: {error}", detail=traceback.format_exc())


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
    elif command == "ops":
        for key in ("operations", "candidates", "archived", "skipped"):
            for item in result.get(key, []):
                extra = f" ({item['reason']})" if item.get("reason") else ""
                print(f"{key} {item['id']} {item.get('kind') or item.get('state')} {item.get('command')}{extra}")
        for key in ("cancelled", "restored", "hint"):
            if result.get(key):
                print(f"{key}: {result[key]}")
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
    except KeyboardInterrupt:
        result = {"state": "blocked", "error": "Operation interrupted"}
    _print(result, args.command, args.json)
    if "exit_code" in result:
        return result["exit_code"]
    if result.get("state") in {"blocked", "approval-required", "waiting-role"}:
        return 3
    return 0 if result.get("valid", True) else 2


if __name__ == "__main__":
    sys.exit(main())
