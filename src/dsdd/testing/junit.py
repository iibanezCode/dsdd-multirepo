"""Read the JUnit results produced by a suite."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from xml.etree import ElementTree


@dataclass(frozen=True)
class TestResult:
    classname: str
    name: str
    status: Literal["passed", "failed", "skipped"]


@dataclass(frozen=True)
class JUnitReport:
    state: Literal["missing", "invalid", "empty", "results"]
    tests: tuple[TestResult, ...] = ()
    diagnostic: str | None = None


def _tag(element: ElementTree.Element) -> str:
    return element.tag.rpartition("}")[2]


def _test_result(testcase: ElementTree.Element) -> TestResult:
    markers = {_tag(child) for child in testcase}
    status: Literal["passed", "failed", "skipped"] = "passed"
    if markers & {"failure", "error"}:
        status = "failed"
    elif "skipped" in markers:
        status = "skipped"
    return TestResult(
        classname=testcase.get("classname", ""),
        name=testcase.get("name", ""),
        status=status,
    )


def read_junit(path: Path) -> JUnitReport:
    try:
        root = ElementTree.parse(path).getroot()
    except FileNotFoundError:
        return JUnitReport("missing")
    except (ElementTree.ParseError, OSError, LookupError) as error:
        return JUnitReport("invalid", diagnostic=str(error))

    if _tag(root) not in {"testsuite", "testsuites"}:
        return JUnitReport("invalid", diagnostic=f"Unexpected JUnit root: {_tag(root)}")

    tests = tuple(
        _test_result(element) for element in root.iter() if _tag(element) == "testcase"
    )
    return JUnitReport("results" if tests else "empty", tests)
