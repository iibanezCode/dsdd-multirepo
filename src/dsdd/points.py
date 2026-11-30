"""Stable verification points and the common evidence evaluator."""

from dataclasses import dataclass
from pathlib import Path
import re

from . import git
from .catalog import ID, Item, value_of
from .errors import Blocked, Invalid
from .storage import digest, identifier, relative_path, sequence, string


@dataclass(frozen=True)
class Link:
    repo: str
    suite: str
    classname: str
    name: str


@dataclass(frozen=True)
class Point:
    case: str
    point: str
    mode: str
    platform: str
    steps: str
    expected: str
    participants: tuple[str, ...]
    links: tuple[Link, ...]
    contract: str | None = None
    interaction: str | None = None
    joint: bool = False

    @property
    def key(self):
        return f"{self.case}/{self.point}"


def from_mapping(data, label="verification points") -> dict[str, Point]:
    result = {}
    for entry in sequence(data, label):
        if not isinstance(entry, dict):
            raise Invalid(f"{label}: expected point mappings")
        case = identifier(entry.get("case"), "case ID", ID)
        point = identifier(entry.get("id"), "verification point ID")
        mode = entry.get("mode")
        participants = tuple(identifier(p, "participant") for p in sequence(entry.get("participants"), label))
        if mode not in {"manual", "automated"} or not participants or len(set(participants)) != len(participants):
            raise Invalid(f"{case}/{point}: expected mode and unique participants")
        links = []
        for link in sequence(entry.get("tests", []), "test links"):
            if not isinstance(link, dict):
                raise Invalid("Expected test link mapping")
            links.append(Link(identifier(link.get("repo"), "link repo"), identifier(link.get("suite"), "link suite"),
                              str(link.get("classname", "")), string(link.get("name"), "JUnit name")))
        contract = entry.get("contract")
        interaction = entry.get("interaction")
        joint = entry.get("joint", False)
        if joint not in (True, False) or type(joint) is not bool:
            raise Invalid(f"{case}/{point}: joint must be a boolean")
        if mode == "automated":
            if not links or len(set(links)) != len(links):
                raise Invalid(f"{case}/{point}: declare unique automated tests")
            if not joint and set(participants) != {link.repo for link in links}:
                raise Invalid(f"{case}/{point}: each participant needs a test")
            if joint and len({(link.repo, link.suite) for link in links}) != 1:
                raise Invalid(f"{case}/{point}: joint verification needs one executor suite")
            if len(participants) > 1 and not joint and not (contract and interaction):
                raise Invalid(f"{case}/{point}: shared verification needs a contract interaction")
        elif links:
            raise Invalid(f"{case}/{point}: manual verification cannot link automated tests")
        item = Point(case, point, mode, string(entry.get("platform"), "verification platform"),
                     string(entry.get("steps"), "verification steps"), string(entry.get("expected"), "expected result"),
                     participants, tuple(links), identifier(contract, "contract") if contract else None,
                     string(interaction, "contract interaction") if interaction else None, joint)
        if item.key in result:
            raise Invalid(f"Duplicate point {item.key}")
        result[item.key] = item
    return result


def mappings(points: list[Point] | tuple[Point, ...]) -> list[dict]:
    return [
        {"case": p.case, "id": p.point, "mode": p.mode, "platform": p.platform, "steps": p.steps,
         "expected": p.expected, "participants": list(p.participants),
         "tests": [vars(link) for link in p.links], **({"contract": p.contract} if p.contract else {}),
         **({"interaction": p.interaction} if p.interaction else {}), **({"joint": True} if p.joint else {})}
        for p in points
    ]


def point_signature(point: Point, candidates: dict, contract: dict | None) -> str:
    return digest([mappings([point]), {repo: candidates[repo] for repo in point.participants}, contract])


def JUnit_name(name: str) -> str:
    return re.sub(r"\(\)$", "", name.strip())


def evaluate(point: Point, attempts: dict, manual: dict, *, local_repo: str | None = None) -> str:
    if point.mode == "manual":
        return manual.get(point.key, {}).get("result", "pending")
    links = tuple(link for link in point.links if local_repo is None or link.repo == local_repo)
    if not links:
        return "pending"
    results = []
    for link in links:
        evidence = attempts.get((link.repo, link.suite))
        tests = [] if not evidence or not evidence["complete"] else [
            test["status"] for test in evidence["tests"]
            if test["classname"] == link.classname and JUnit_name(test["name"]) == JUnit_name(link.name)
        ]
        if "failed" in tests:
            results.append("failed")
        elif not tests or "skipped" in tests:
            results.append("pending")
        else:
            results.append("passed")
    return "failed" if "failed" in results else "pending" if "pending" in results else "passed"


def verify_contract(product, contract: dict, candidates: dict, participants: tuple[str, ...]) -> None:
    name = relative_path(contract.get("path"), "contract path")
    path = f"contracts/{name}"
    source = git.blob(product.root, string(contract.get("revision"), "contract revision"), path)
    if source is None or digest(source) != contract.get("sha256"):
        raise Blocked(f"Contract source differs from its frozen hash: {name}")
    for repo in participants:
        if repo == product.docs.name:
            continue
        copy = git.blob(product.resolve_repo(repo).path, candidates[repo], path)
        if copy != source:
            raise Blocked(f"{repo}: contract copy differs from the frozen source: {name}")


def check_case_points(item: Item, points: list[Point]):
    declarations = {}
    for pair in value_of(item, "Verification").split("·"):
        platform, separator, mode = pair.strip().partition(":")
        if not separator or mode.strip().lower() not in {"manual", "automated"}:
            raise Invalid(f"{item.id}: invalid Verification declaration")
        declarations.setdefault(platform.strip(), set()).add(mode.strip().lower())
    covered = {(point.platform, point.mode) for point in points}
    if not covered or covered != {(platform, mode) for platform, modes in declarations.items() for mode in modes}:
        raise Blocked(f"{item.id}: verification points must cover its declared platforms and modes")
