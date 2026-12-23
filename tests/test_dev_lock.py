"""The hashed locks under requirements/ agree with pyproject.toml, so a stale lock fails; needs no service."""

from __future__ import annotations

import re
import tomllib
from typing import Any

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

from dev_tools.verify import REPO_ROOT

DEV_COMMAND = (
    "pip-compile --extra dev --generate-hashes --allow-unsafe --strip-extras -o requirements/dev.lock pyproject.toml"
)
LOWEST_COMMAND = (
    "pip-compile --generate-hashes --allow-unsafe --strip-extras -o requirements/lowest.lock requirements/lowest.in"
)
PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?==([^\s;\\]+)")


def read(path: str) -> str:
    return (REPO_ROOT / path).read_text(encoding="utf-8")


def project_table(text: str) -> dict[str, Any]:
    return tomllib.loads(text)["project"]


def requirements(project: dict[str, Any], *extras: str) -> list[Requirement]:
    """The base dependencies and those of the named extras."""
    lines = list(project["dependencies"])
    for extra in extras:
        lines += project["optional-dependencies"][extra]
    return [Requirement(line) for line in lines]


def parse_pins(text: str) -> dict[str, Version]:
    matches = (PIN.match(line) for line in text.splitlines())
    return {canonicalize_name(match[1]): Version(match[2]) for match in matches if match}


def parse_direct(text: str, project_name: str) -> set[str]:
    """The packages pip-compile marks as required by the project itself, on the `via` line or in its list."""
    source = f"{project_name} (pyproject.toml)"
    marks = {f"# via {source}", f"#   {source}"}
    direct: set[str] = set()
    current = ""
    for line in text.splitlines():
        if match := PIN.match(line):
            current = canonicalize_name(match[1])
        elif line.strip() in marks:
            direct.add(current)
    return direct


def unsatisfied_in_dev_lock(project: dict[str, Any], lock: str) -> list[str]:
    pins = parse_pins(lock)
    problems = []
    for wanted in requirements(project, *project["optional-dependencies"]):
        pinned = pins.get(canonicalize_name(wanted.name))
        if pinned is None or not wanted.specifier.contains(pinned, prereleases=True):
            problems.append(
                f"{wanted.name}: dev.lock pins {pinned or 'nothing'}, pyproject.toml asks for {wanted}; "
                f"regenerate: {DEV_COMMAND}"
            )
    return problems


def wrongly_marked_in_dev_lock(project: dict[str, Any], lock: str) -> list[str]:
    declared = {canonicalize_name(wanted.name) for wanted in requirements(project, "dev")}
    marked = parse_direct(lock, project["name"])
    return [
        f"{name}: {'dev.lock still marks it' if name in marked else 'dev.lock does not mark it'} as required by "
        f"pyproject.toml; regenerate: {DEV_COMMAND}"
        for name in sorted(declared ^ marked)
    ]


def off_the_floor(project: dict[str, Any], text: str, filename: str) -> list[str]:
    """Runtime requirements that `text` does not pin at exactly their `>=` bound."""
    pins = parse_pins(text)
    problems = []
    for wanted in requirements(project, "binary", "s3"):
        floors = [Version(bound.version) for bound in wanted.specifier if bound.operator == ">="]
        pinned = pins.get(canonicalize_name(wanted.name))
        if [pinned] != floors:
            problems.append(
                f"{wanted.name}: {filename} pins {pinned or 'nothing'}, pyproject.toml asks for {wanted}; "
                f"pin its floor in requirements/lowest.in and regenerate: {LOWEST_COMMAND}"
            )
    return problems


def binary_not_matched(lock: str, path: str) -> list[str]:
    """The `binary` extra: a lock pins psycopg-binary at the version of psycopg."""
    pins = parse_pins(lock)
    driver, binary = pins.get("psycopg"), pins.get("psycopg-binary")
    if binary is not None and binary == driver:
        return []
    remedy = f"regenerate: {DEV_COMMAND}"
    if path == "requirements/lowest.lock":
        remedy = f"keep psycopg[binary] in requirements/lowest.in and regenerate: {LOWEST_COMMAND}"
    return [f"psycopg-binary: {path} pins {binary or 'nothing'} beside psycopg {driver}; {remedy}"]


def test_the_dev_lock_satisfies_every_declared_requirement() -> None:
    assert unsatisfied_in_dev_lock(project_table(read("pyproject.toml")), read("requirements/dev.lock")) == []


def test_the_dev_lock_marks_exactly_the_direct_requirements() -> None:
    assert wrongly_marked_in_dev_lock(project_table(read("pyproject.toml")), read("requirements/dev.lock")) == []


@pytest.mark.parametrize("path", ["requirements/lowest.in", "requirements/lowest.lock"])
def test_the_lowest_files_pin_every_runtime_floor(path: str) -> None:
    assert off_the_floor(project_table(read("pyproject.toml")), read(path), path) == []


@pytest.mark.parametrize("path", ["requirements/dev.lock", "requirements/lowest.lock"])
def test_each_lock_pins_the_binary_driver_at_the_driver_version(path: str) -> None:
    assert binary_not_matched(read(path), path) == []


@pytest.mark.parametrize("path", ["requirements/dev.lock", "requirements/lowest.lock"])
@pytest.mark.parametrize("replacement", ["psycopg-binary==3.2.0", "not-psycopg-binary==3.2.0"])
def test_a_missing_or_unmatched_binary_pin_is_reported(path: str, replacement: str) -> None:
    lock, count = re.subn(r"(?m)^psycopg-binary==\S+", replacement, read(path))
    assert count == 1
    [problem] = binary_not_matched(lock, path)
    command = DEV_COMMAND if path == "requirements/dev.lock" else LOWEST_COMMAND
    assert problem.startswith(f"psycopg-binary: {path} pins ") and command in problem


@pytest.mark.parametrize("replacement", ["ruff==0.5.0", "not-ruff==0.6.0"])
def test_an_outdated_or_missing_dev_pin_is_reported(replacement: str) -> None:
    lock, count = re.subn(r"(?m)^ruff==\S+", replacement, read("requirements/dev.lock"))
    assert count == 1
    [problem] = unsatisfied_in_dev_lock(project_table(read("pyproject.toml")), lock)
    assert problem.startswith("ruff: ") and DEV_COMMAND in problem


def test_a_removed_or_unlocked_requirement_is_reported() -> None:
    text = read("pyproject.toml")
    removed = text.replace('    "ruff>=0.6,<1.0",\n', "")
    added = text.replace('    "ruff>=0.6,<1.0",\n', '    "ruff>=0.6,<1.0",\n    "six",\n')
    assert removed != text and added != text
    lock = read("requirements/dev.lock")
    [stale] = wrongly_marked_in_dev_lock(project_table(removed), lock)
    assert stale.startswith("ruff: dev.lock still marks it") and DEV_COMMAND in stale
    [unmarked] = wrongly_marked_in_dev_lock(project_table(added), lock)
    assert unmarked.startswith("six: dev.lock does not mark it") and DEV_COMMAND in unmarked


@pytest.mark.parametrize("path", ["requirements/lowest.in", "requirements/lowest.lock"])
def test_a_pin_off_its_floor_is_reported(path: str) -> None:
    text = read(path)
    moved = text.replace("boto3==1.36.0", "boto3==1.36.1")
    assert moved != text
    [problem] = off_the_floor(project_table(read("pyproject.toml")), moved, path)
    assert problem.startswith(f"boto3: {path} pins 1.36.1") and LOWEST_COMMAND in problem
