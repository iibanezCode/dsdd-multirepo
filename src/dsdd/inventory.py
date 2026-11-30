"""Inventory entry points using only pinned candidate files."""

from pathlib import PurePosixPath
import ast

from . import git
from .errors import Invalid
from .storage import yaml_data

HTTP = {"get", "post", "put", "patch", "delete", "head", "options", "websocket"}


def _entry(repo, sha, path, key, *, line=None, symbol=None):
    return {"id": f"{repo}:{key}", "repo": repo, "sha": sha, "path": path, "line": line,
            "symbol": symbol, "state": "inferred", "requirements": []}


def _fastapi(repo, sha, paths, read):
    result = []
    for path in paths:
        if not path.endswith(".py") or any(piece in {"tests", "migrations", "versions"} for piece in path.split("/")):
            continue
        try:
            module = ast.parse(read(path), filename=path)
        except SyntaxError:
            continue
        for function in ast.walk(module):
            if not isinstance(function, (ast.AsyncFunctionDef, ast.FunctionDef)):
                continue
            for decorator in function.decorator_list:
                if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute):
                    verb = decorator.func.attr
                    if verb in HTTP and decorator.args and isinstance(decorator.args[0], ast.Constant):
                        route = decorator.args[0].value
                        if isinstance(route, str) and route.startswith("/"):
                            result.append(_entry(repo, sha, path, f"{verb.upper()} {route} @{path}",
                                                 line=function.lineno, symbol=function.name))
    return result


def _next(repo, sha, paths, read):
    result = []
    for path in paths:
        parts = path.split("/")
        if parts[0] == "src":
            parts = parts[1:]
        if len(parts) < 2 or parts[0] != "app":
            continue
        leaf = PurePosixPath(parts[-1])
        if leaf.stem in {"page", "route"} and leaf.suffix in {".ts", ".tsx", ".js", ".jsx"}:
            route = "/" + "/".join(segment for segment in parts[1:-1] if not segment.startswith("("))
            result.append(_entry(repo, sha, path, f"{leaf.stem} {route}", line=1))
    return result


def _compose(repo, sha, paths, read):
    result = []
    for path in paths:
        if PurePosixPath(path).name not in {"compose.yaml", "compose.yml", "docker-compose.yml", "docker-compose.yaml"}:
            continue
        try:
            compose = yaml_data(read(path), path)
        except Invalid:
            continue
        services = compose.get("services", {})
        if isinstance(services, dict):
            for name in services:
                result.append(_entry(repo, sha, path, f"service {name} @{path}", symbol=str(name)))
    return result


EXTRACTORS = {"fastapi": _fastapi, "nextjs": _next, "compose": _compose}


def inspect(product, heads):
    repositories = {}
    entries = []
    for name, sha in heads.items():
        repo = product.resolve_repo(name)
        paths = git.files(repo.path, sha)
        extractor = EXTRACTORS.get(repo.stack.lower())
        found = extractor(name, sha, paths, lambda path: git.blob(repo.path, sha, path)) if extractor else []
        entries.extend(found)
        repositories[name] = {"stack": repo.stack, "file_count": len(paths), "routes": found,
                              "entry_points_supported": bool(extractor),
                              "paths": [] if extractor else paths}
    return {"baseline": heads, "repositories": repositories, "entries": entries}
