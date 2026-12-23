"""Project Ulduar: a vault and observatory for data projects.

Freya (catalog and lineage) and Hodir (cold archive) are built, each behind its own
facade, `ulduar.freya` and `ulduar.hodir`; the other components arrive phase by phase, see ROADMAP.md.
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("project-ulduar")
except PackageNotFoundError:  # a bare checkout that was never installed
    __version__ = "0+unknown"
