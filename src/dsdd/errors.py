"""Errors shared by operations and the CLI."""

from dataclasses import dataclass


class DSDDError(Exception):
    exit_code = 4


class Invalid(DSDDError):
    exit_code = 2


class Blocked(DSDDError):
    exit_code = 3


@dataclass(frozen=True)
class Diagnostic:
    code: str
    message: str
    scope: str
    severity: str = "error"
