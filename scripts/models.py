"""Small shared contract. Only recovery mutates live game files."""

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Context:
    game: str
    root: Path
    workshop: Path | None = None
    user: Path | None = None
    profile: str = ""
    build: str = ""
    appid: str = ""


@dataclass
class Mod:
    id: str
    name: str
    path: Path
    version: str = ""
    requires: list[str] = field(default_factory=list)
    before: list[str] = field(default_factory=list)
    after: list[str] = field(default_factory=list)
    active: bool | None = None
    minimum: dict[str, str] = field(default_factory=dict)
    source: str = "local"
    metadata: dict = field(default_factory=dict)


@dataclass
class Report:
    ctx: Context
    mods: list[Mod] = field(default_factory=list)
    active: list[str] = field(default_factory=list)
    logs: list[Path] = field(default_factory=list)
    config: Path | None = None
    issues: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    writable: bool = False

    def issue(self, code, detail, source="", severity="warning"):
        self.issues.append(
            {"code": code, "detail": detail, "source": str(source), "severity": severity}
        )


@dataclass
class Changes:
    files: dict[Path, bytes] = field(default_factory=dict)
    moves: list[tuple[Path, Path]] = field(default_factory=list)
