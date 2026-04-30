from __future__ import annotations

import argparse
import base64
import csv
import dataclasses
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk


APP_NAME = "Project Standardization Agent"
SOURCE_EXTENSIONS = {".py": "python", ".php": "php"}
PROJECT_MARKERS = {
    ".git",
    "README.md",
    "readme.md",
    "pyproject.toml",
    "requirements.txt",
    "setup.py",
    "composer.json",
    "index.php",
}
DEFAULT_IGNORED_NAMES = {
    ".git",
    ".idea",
    ".vscode",
    ".cursor",
    "__pycache__",
    "node_modules",
    "vendor",
    "dist",
    "build",
    ".venv",
    "venv",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}
SECRET_PATTERNS = [
    re.compile(r"ghp_[A-Za-z0-9_]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"sk-proj-[A-Za-z0-9_-]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*['\"][^'\"]{8,}['\"]"),
]


DEFAULT_CONFIG = {
    "github": {
        "default_repository_url": "https://github.com/Alex-Doss/velikaya-standartizaciya.git",
        "branch_prefix": "standardize",
        "token": "",
    },
    "scan": {
        "roots": [],
        "max_depth": 6,
        "min_score": 25,
        "ignored_names": sorted(DEFAULT_IGNORED_NAMES),
    },
    "standardization": {
        "workspace_dir": "",
        "target_directory": "standardized-projects",
        "apply_source_headers": False,
    },
    "schedule": {
        "enabled": False,
        "interval_minutes": 60,
        "auto_publish": False,
    },
    "published_fingerprints": [],
}


@dataclasses.dataclass
class ProjectCandidate:
    name: str
    path: str
    kind: str
    languages: dict[str, int]
    file_count: int
    source_file_count: int
    total_size: int
    score: int
    reasons: list[str]
    risks: list[str]
    fingerprint: str


@dataclasses.dataclass
class StandardizedPackage:
    candidate: ProjectCandidate
    package_dir: Path
    slug: str
    created_at: str


def deep_merge(base: dict, override: dict) -> dict:
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def find_repo_root(start: Path) -> Path | None:
    current = start.resolve()
    if current.is_file():
        current = current.parent
    for parent in [current, *current.parents]:
        if (parent / ".git").exists():
            return parent
    return None


def default_config_path() -> Path:
    env_path = os.environ.get("VSA_AGENT_CONFIG")
    if env_path:
        return Path(env_path)

    repo_root = find_repo_root(Path.cwd())
    if repo_root:
        return repo_root.parent / ".config" / "project-standardization-agent" / "config.json"

    return Path.home() / ".config" / "project-standardization-agent" / "config.json"


def load_config(config_path: Path) -> dict:
    if not config_path.exists():
        return dict(DEFAULT_CONFIG)
    with config_path.open("r", encoding="utf-8") as file:
        loaded = json.load(file)
    return deep_merge(DEFAULT_CONFIG, loaded)


def save_config(config_path: Path, config: dict) -> None:
    config_path.parent.mkdir(parents=True, exist_ok=True)
    with config_path.open("w", encoding="utf-8") as file:
        json.dump(config, file, ensure_ascii=False, indent=2)


def slugify(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9а-яёіїєґ_-]+", "-", text, flags=re.IGNORECASE)
    text = re.sub(r"-{2,}", "-", text).strip("-_")
    return text or "project"


def safe_read_text(path: Path, max_bytes: int = 250_000) -> str:
    try:
        data = path.read_bytes()[:max_bytes]
    except OSError:
        return ""
    for encoding in ("utf-8", "cp1251", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return ""


def run_command(arguments: list[str], cwd: Path | None = None, token: str = "") -> subprocess.CompletedProcess:
    command = list(arguments)
    if token and command and command[0] == "git":
        basic = base64.b64encode(f"x-access-token:{token}".encode("ascii")).decode("ascii")
        command = ["git", "-c", f"http.extraHeader=AUTHORIZATION: basic {basic}", *command[1:]]

    return subprocess.run(
        command,
        cwd=str(cwd) if cwd else None,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        shell=False,
    )


class ProjectDiscoverer:
    def __init__(self, ignored_names: list[str], max_depth: int):
        self.ignored_names = set(ignored_names or DEFAULT_IGNORED_NAMES)
        self.max_depth = max_depth

    def discover(self, roots: list[str], limit: int = 300) -> list[ProjectCandidate]:
        candidates: list[ProjectCandidate] = []
        seen: set[str] = set()

        for root_text in roots:
            root = Path(root_text).expanduser()
            if not root.exists():
                continue
            if root.is_file() and root.suffix.lower() in SOURCE_EXTENSIONS:
                candidate = self.evaluate(root, "single-file")
                candidates.append(candidate)
                seen.add(str(root.resolve()).lower())
                continue
            if not root.is_dir():
                continue

            for current, dirs, files in os.walk(root):
                current_path = Path(current)
                if self._depth(root, current_path) > self.max_depth:
                    dirs[:] = []
                    continue

                dirs[:] = [name for name in dirs if name not in self.ignored_names]
                if str(current_path.resolve()).lower() in seen:
                    continue

                if self._looks_like_project(current_path, files):
                    candidate = self.evaluate(current_path, "directory")
                    if candidate.source_file_count > 0:
                        candidates.append(candidate)
                        seen.add(str(current_path.resolve()).lower())
                        if len(candidates) >= limit:
                            return sorted(candidates, key=lambda item: item.score, reverse=True)

        return sorted(candidates, key=lambda item: item.score, reverse=True)

    def evaluate(self, path: Path, kind: str) -> ProjectCandidate:
        files = [path] if path.is_file() else self._list_files(path)
        source_files = [file for file in files if file.suffix.lower() in SOURCE_EXTENSIONS]
        languages: dict[str, int] = {}
        total_size = 0

        for file in files:
            try:
                total_size += file.stat().st_size
            except OSError:
                pass
            language = SOURCE_EXTENSIONS.get(file.suffix.lower())
            if language:
                languages[language] = languages.get(language, 0) + 1

        reasons: list[str] = []
        risks: list[str] = []
        score = 0

        if source_files:
            score += 30
            reasons.append(f"source files: {len(source_files)}")
        if path.is_dir() and (path / ".git").exists():
            score += 10
            reasons.append("git repository")
        if path.is_dir() and any((path / name).exists() for name in ("README.md", "readme.md")):
            score += 10
            reasons.append("readme present")
        if path.is_dir() and any((path / name).exists() for name in ("tests", "test")):
            score += 8
            reasons.append("tests folder present")
        if path.is_dir() and any((path / name).exists() for name in ("pyproject.toml", "composer.json")):
            score += 8
            reasons.append("quality metadata present")
        if languages.get("python"):
            score += 5
            reasons.append("python")
        if languages.get("php"):
            score += 5
            reasons.append("php")

        if len(files) > 1500:
            risks.append("large project")
            score -= 5
        if total_size > 200 * 1024 * 1024:
            risks.append("large size")
            score -= 5

        secret_hits = self._scan_for_secrets(source_files[:100])
        if secret_hits:
            risks.append(f"possible secrets: {len(secret_hits)}")
            score -= 20

        fingerprint = self._fingerprint(path, files, source_files)

        return ProjectCandidate(
            name=path.stem if path.is_file() else path.name,
            path=str(path.resolve()),
            kind=kind,
            languages=languages,
            file_count=len(files),
            source_file_count=len(source_files),
            total_size=total_size,
            score=max(score, 0),
            reasons=reasons,
            risks=risks,
            fingerprint=fingerprint,
        )

    def _looks_like_project(self, current_path: Path, files: list[str]) -> bool:
        file_names = set(files)
        if file_names.intersection(PROJECT_MARKERS):
            return True
        source_count = sum(1 for name in files if Path(name).suffix.lower() in SOURCE_EXTENSIONS)
        return source_count > 0

    def _list_files(self, root: Path) -> list[Path]:
        result: list[Path] = []
        for current, dirs, files in os.walk(root):
            current_path = Path(current)
            if self._depth(root, current_path) > self.max_depth:
                dirs[:] = []
                continue
            dirs[:] = [name for name in dirs if name not in self.ignored_names]
            for name in files:
                result.append(current_path / name)
                if len(result) >= 5000:
                    return result
        return result

    def _scan_for_secrets(self, files: list[Path]) -> list[str]:
        hits: list[str] = []
        for file in files:
            text = safe_read_text(file)
            if not text:
                continue
            for pattern in SECRET_PATTERNS:
                if pattern.search(text):
                    hits.append(str(file))
                    break
        return hits

    @staticmethod
    def _depth(root: Path, current_path: Path) -> int:
        try:
            return len(current_path.relative_to(root).parts)
        except ValueError:
            return 0

    @staticmethod
    def _fingerprint(path: Path, files: list[Path], source_files: list[Path]) -> str:
        digest = hashlib.sha256()
        digest.update(str(path.resolve()).encode("utf-8", errors="ignore"))
        digest.update(str(len(files)).encode("ascii"))
        digest.update(str(len(source_files)).encode("ascii"))
        try:
            digest.update(str(path.stat().st_mtime_ns).encode("ascii"))
        except OSError:
            pass
        return digest.hexdigest()[:24]


class Standardizer:
    def __init__(self, workspace_dir: Path, ignored_names: list[str]):
        self.workspace_dir = workspace_dir
        self.ignored_names = set(ignored_names or DEFAULT_IGNORED_NAMES)

    def standardize(self, candidate: ProjectCandidate, apply_source_headers: bool = False) -> StandardizedPackage:
        created_at = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        slug = slugify(candidate.name)
        package_dir = self.workspace_dir / "standardized" / f"{slug}-{created_at}"
        source_dir = package_dir / "source"
        package_dir.mkdir(parents=True, exist_ok=True)

        source_path = Path(candidate.path)
        if source_path.is_file():
            source_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_path, source_dir / source_path.name)
        else:
            shutil.copytree(source_path, source_dir, ignore=self._ignore_copy)

        if apply_source_headers:
            self._apply_headers(source_dir, candidate)

        all_files = [file for file in source_dir.rglob("*") if file.is_file()]
        self._write_source_map(package_dir / "SOURCE_MAP.csv", source_dir, all_files)
        self._write_manifest(package_dir / "PROJECT_STANDARD.yml", candidate, slug, created_at)
        self._write_report(package_dir / "STANDARDIZATION_REPORT.md", candidate, source_dir)
        self._write_readme(package_dir / "README_STANDARDIZATION.md", candidate)
        self._write_risks(package_dir / "RISKS.md", candidate)
        self._ensure_quality_files(source_dir, candidate)

        return StandardizedPackage(candidate=candidate, package_dir=package_dir, slug=slug, created_at=created_at)

    def _ignore_copy(self, directory: str, names: list[str]) -> set[str]:
        ignored: set[str] = set()
        for name in names:
            if name in self.ignored_names:
                ignored.add(name)
            if name.lower().endswith((".zip", ".7z", ".rar", ".tmp", ".log", ".bak")):
                ignored.add(name)
        return ignored

    def _apply_headers(self, source_dir: Path, candidate: ProjectCandidate) -> None:
        for file in source_dir.rglob("*"):
            if not file.is_file() or file.suffix.lower() not in SOURCE_EXTENSIONS:
                continue
            text = safe_read_text(file)
            if not text or "Great Standardization candidate" in text[:500]:
                continue
            if file.suffix.lower() == ".py":
                header = '"""Great Standardization candidate. Review before production use."""\n\n'
                file.write_text(header + text, encoding="utf-8")
            elif file.suffix.lower() == ".php":
                if text.lstrip().startswith("<?php"):
                    text = re.sub(r"<\?php", "<?php\n// Great Standardization candidate. Review before production use.", text, count=1)
                    file.write_text(text, encoding="utf-8")

    def _write_source_map(self, path: Path, source_dir: Path, files: list[Path]) -> None:
        with path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.writer(file)
            writer.writerow(["relative_path", "extension", "size_bytes"])
            for item in sorted(files):
                try:
                    size = item.stat().st_size
                except OSError:
                    size = 0
                writer.writerow([item.relative_to(source_dir).as_posix(), item.suffix.lower(), size])

    def _write_manifest(self, path: Path, candidate: ProjectCandidate, slug: str, created_at: str) -> None:
        languages = ", ".join(f"{name}:{count}" for name, count in candidate.languages.items()) or "unknown"
        content = f"""id: {slug}
standard: great-standardization-base
standard_level: L2
created_at: {created_at}
original_path: "{candidate.path}"
project_kind: {candidate.kind}
languages: "{languages}"
file_count: {candidate.file_count}
source_file_count: {candidate.source_file_count}
score: {candidate.score}
fingerprint: {candidate.fingerprint}
preserve_originals: true
publish_to_main: false
"""
        path.write_text(content, encoding="utf-8")

    def _write_report(self, path: Path, candidate: ProjectCandidate, source_dir: Path) -> None:
        reasons = "\n".join(f"- {item}" for item in candidate.reasons) or "- No positive signals recorded."
        risks = "\n".join(f"- {item}" for item in candidate.risks) or "- No critical risks detected by the initial scanner."
        content = f"""# Standardization Report

## Project

- Name: `{candidate.name}`
- Original path: `{candidate.path}`
- Kind: `{candidate.kind}`
- Score: `{candidate.score}`
- Fingerprint: `{candidate.fingerprint}`

## Detected Languages

{json.dumps(candidate.languages, ensure_ascii=False, indent=2)}

## Positive Signals

{reasons}

## Risks

{risks}

## Applied Standardization

- Original files were copied into `source/`.
- `PROJECT_STANDARD.yml` was generated.
- `SOURCE_MAP.csv` was generated.
- `RISKS.md` was generated.
- Baseline quality files were added when absent.

## Human Review Required

Before merging this branch, review:

- whether the project purpose is described correctly;
- whether any secrets or private data remain;
- whether generated quality files match the actual runtime;
- whether code adaptation should proceed to level L3.
"""
        path.write_text(content, encoding="utf-8")

    def _write_readme(self, path: Path, candidate: ProjectCandidate) -> None:
        content = f"""# {candidate.name}

This package is a standardized copy prepared by the Project Standardization Agent for the Great Standardization research workflow.

The original project was not modified.

## Contents

- `source/` - copied project files;
- `PROJECT_STANDARD.yml` - standardization manifest;
- `STANDARDIZATION_REPORT.md` - agent report;
- `SOURCE_MAP.csv` - file inventory;
- `RISKS.md` - risk notes.
"""
        path.write_text(content, encoding="utf-8")

    def _write_risks(self, path: Path, candidate: ProjectCandidate) -> None:
        risks = candidate.risks or ["No critical risks detected by the initial scanner."]
        content = "# Risks\n\n" + "\n".join(f"- {item}" for item in risks) + "\n"
        path.write_text(content, encoding="utf-8")

    def _ensure_quality_files(self, source_dir: Path, candidate: ProjectCandidate) -> None:
        if not (source_dir / ".gitignore").exists():
            (source_dir / ".gitignore").write_text(
                "__pycache__/\n*.pyc\n.env\n.env.*\nvendor/\nnode_modules/\ndist/\nbuild/\n*.log\n",
                encoding="utf-8",
            )

        if candidate.languages.get("python") and not (source_dir / "pyproject.toml").exists():
            (source_dir / "pyproject.toml").write_text(
                '[tool.ruff]\nline-length = 100\n\n[tool.pytest.ini_options]\ntestpaths = ["tests"]\n',
                encoding="utf-8",
            )

        if candidate.languages.get("php") and not (source_dir / "composer.json").exists():
            composer = {
                "name": f"great-standardization/{slugify(candidate.name)}",
                "description": "Standardized PHP project package.",
                "type": "project",
                "require": {},
                "require-dev": {},
            }
            (source_dir / "composer.json").write_text(json.dumps(composer, ensure_ascii=False, indent=2), encoding="utf-8")


class GitHubPublisher:
    def __init__(self, repo_url: str, token: str = ""):
        self.repo_url = repo_url
        self.token = token

    def publish(self, package: StandardizedPackage, branch_prefix: str, target_directory: str) -> tuple[str, str]:
        branch_name = f"{branch_prefix.rstrip('/')}/{package.slug}-{package.created_at}"
        temp_root = Path(tempfile.mkdtemp(prefix="vsa-publish-"))
        clone_dir = temp_root / "repo"

        try:
            result = run_command(["git", "clone", self.repo_url, str(clone_dir)], token=self.token)
            self._require_ok(result, "git clone")

            result = run_command(["git", "checkout", "-B", branch_name], cwd=clone_dir)
            self._require_ok(result, "git checkout")

            destination = clone_dir / target_directory.strip("/\\") / package.slug
            if destination.exists():
                shutil.rmtree(destination)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(package.package_dir, destination)

            run_command(["git", "add", "-A"], cwd=clone_dir)
            status = run_command(["git", "status", "--porcelain"], cwd=clone_dir)
            self._require_ok(status, "git status")
            if not status.stdout.strip():
                return branch_name, "No changes to publish."

            message = f"Standardize project {package.candidate.name}"
            result = run_command(["git", "commit", "-m", message], cwd=clone_dir)
            self._require_ok(result, "git commit")

            result = run_command(["git", "push", "-u", "origin", branch_name], cwd=clone_dir, token=self.token)
            self._require_ok(result, "git push")
            return branch_name, "Published."
        finally:
            shutil.rmtree(temp_root, ignore_errors=True)

    @staticmethod
    def _require_ok(result: subprocess.CompletedProcess, label: str) -> None:
        if result.returncode != 0:
            message = result.stderr.strip() or result.stdout.strip() or f"{label} failed"
            raise RuntimeError(message)


class AgentGui:
    def __init__(self, root: tk.Tk, config_path: Path):
        self.root = root
        self.config_path = config_path
        self.config = load_config(config_path)
        self.candidates: list[ProjectCandidate] = []
        self.packages: dict[str, StandardizedPackage] = {}
        self.schedule_running = False

        self.repo_url = tk.StringVar(value=self.config["github"].get("default_repository_url", ""))
        self.branch_prefix = tk.StringVar(value=self.config["github"].get("branch_prefix", "standardize"))
        self.workspace_dir = tk.StringVar(value=self._workspace_dir())
        self.target_directory = tk.StringVar(value=self.config["standardization"].get("target_directory", "standardized-projects"))
        self.max_depth = tk.IntVar(value=int(self.config["scan"].get("max_depth", 6)))
        self.min_score = tk.IntVar(value=int(self.config["scan"].get("min_score", 25)))
        self.interval_minutes = tk.IntVar(value=int(self.config["schedule"].get("interval_minutes", 60)))
        self.auto_publish = tk.BooleanVar(value=bool(self.config["schedule"].get("auto_publish", False)))
        self.apply_source_headers = tk.BooleanVar(value=bool(self.config["standardization"].get("apply_source_headers", False)))

        self._build_ui()
        self._load_roots()

    def _workspace_dir(self) -> str:
        configured = self.config["standardization"].get("workspace_dir")
        if configured:
            return configured
        repo_root = find_repo_root(Path.cwd()) or Path.cwd()
        return str(repo_root.parent / ".agent-workspace" / "project-standardization-agent")

    def _build_ui(self) -> None:
        self.root.title(APP_NAME)
        self.root.geometry("1320x860")

        top = ttk.Frame(self.root, padding=8)
        top.pack(side=tk.TOP, fill=tk.X)

        ttk.Label(top, text="GitHub repo").grid(row=0, column=0, sticky="w")
        ttk.Entry(top, textvariable=self.repo_url, width=86).grid(row=0, column=1, sticky="we", padx=6)
        ttk.Label(top, text="Branch prefix").grid(row=0, column=2, sticky="w")
        ttk.Entry(top, textvariable=self.branch_prefix, width=22).grid(row=0, column=3, sticky="we", padx=6)

        ttk.Label(top, text="Workspace").grid(row=1, column=0, sticky="w")
        ttk.Entry(top, textvariable=self.workspace_dir, width=86).grid(row=1, column=1, sticky="we", padx=6)
        ttk.Button(top, text="Browse", command=self._select_workspace).grid(row=1, column=2, sticky="we")
        ttk.Label(top, text="Target dir").grid(row=1, column=3, sticky="w")
        ttk.Entry(top, textvariable=self.target_directory, width=24).grid(row=1, column=4, sticky="we", padx=6)

        top.grid_columnconfigure(1, weight=1)

        body = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        body.pack(fill=tk.BOTH, expand=True, padx=8, pady=4)

        left = ttk.Frame(body, padding=6)
        right = ttk.Frame(body, padding=6)
        body.add(left, weight=1)
        body.add(right, weight=3)

        ttk.Label(left, text="Scan roots").pack(anchor="w")
        self.roots_list = tk.Listbox(left, height=12)
        self.roots_list.pack(fill=tk.X, pady=4)

        root_buttons = ttk.Frame(left)
        root_buttons.pack(fill=tk.X)
        ttk.Button(root_buttons, text="Add folder", command=self._add_root).pack(side=tk.LEFT, padx=2)
        ttk.Button(root_buttons, text="Remove", command=self._remove_root).pack(side=tk.LEFT, padx=2)
        ttk.Button(root_buttons, text="Save config", command=self._save_from_ui).pack(side=tk.LEFT, padx=2)

        options = ttk.LabelFrame(left, text="Options", padding=6)
        options.pack(fill=tk.X, pady=10)
        ttk.Label(options, text="Max depth").grid(row=0, column=0, sticky="w")
        ttk.Spinbox(options, from_=1, to=20, textvariable=self.max_depth, width=8).grid(row=0, column=1, sticky="w")
        ttk.Label(options, text="Min score").grid(row=1, column=0, sticky="w")
        ttk.Spinbox(options, from_=0, to=100, textvariable=self.min_score, width=8).grid(row=1, column=1, sticky="w")
        ttk.Checkbutton(options, text="Apply source headers (L3)", variable=self.apply_source_headers).grid(row=2, column=0, columnspan=2, sticky="w")

        schedule = ttk.LabelFrame(left, text="Schedule", padding=6)
        schedule.pack(fill=tk.X, pady=10)
        ttk.Label(schedule, text="Interval minutes").grid(row=0, column=0, sticky="w")
        ttk.Spinbox(schedule, from_=1, to=1440, textvariable=self.interval_minutes, width=8).grid(row=0, column=1, sticky="w")
        ttk.Checkbutton(schedule, text="Auto publish", variable=self.auto_publish).grid(row=1, column=0, columnspan=2, sticky="w")
        ttk.Button(schedule, text="Start schedule", command=self._start_schedule).grid(row=2, column=0, sticky="we", pady=3)
        ttk.Button(schedule, text="Stop", command=self._stop_schedule).grid(row=2, column=1, sticky="we", pady=3)

        actions = ttk.Frame(right)
        actions.pack(fill=tk.X)
        ttk.Button(actions, text="Scan", command=self._scan_clicked).pack(side=tk.LEFT, padx=3)
        ttk.Button(actions, text="Standardize selected", command=self._standardize_clicked).pack(side=tk.LEFT, padx=3)
        ttk.Button(actions, text="Publish selected package", command=self._publish_clicked).pack(side=tk.LEFT, padx=3)

        columns = ("score", "name", "kind", "languages", "risks", "path")
        self.tree = ttk.Treeview(right, columns=columns, show="headings", height=18)
        for column in columns:
            self.tree.heading(column, text=column)
        self.tree.column("score", width=60, anchor="center")
        self.tree.column("name", width=180)
        self.tree.column("kind", width=90)
        self.tree.column("languages", width=130)
        self.tree.column("risks", width=220)
        self.tree.column("path", width=560)
        self.tree.pack(fill=tk.BOTH, expand=True, pady=6)

        ttk.Label(right, text="Log").pack(anchor="w")
        self.log_text = tk.Text(right, height=12)
        self.log_text.pack(fill=tk.BOTH, expand=False)

    def _load_roots(self) -> None:
        self.roots_list.delete(0, tk.END)
        for item in self.config["scan"].get("roots", []):
            self.roots_list.insert(tk.END, item)

    def _roots(self) -> list[str]:
        return [self.roots_list.get(index) for index in range(self.roots_list.size())]

    def _save_from_ui(self) -> None:
        self.config["github"]["default_repository_url"] = self.repo_url.get().strip()
        self.config["github"]["branch_prefix"] = self.branch_prefix.get().strip() or "standardize"
        self.config["scan"]["roots"] = self._roots()
        self.config["scan"]["max_depth"] = int(self.max_depth.get())
        self.config["scan"]["min_score"] = int(self.min_score.get())
        self.config["standardization"]["workspace_dir"] = self.workspace_dir.get().strip()
        self.config["standardization"]["target_directory"] = self.target_directory.get().strip() or "standardized-projects"
        self.config["standardization"]["apply_source_headers"] = bool(self.apply_source_headers.get())
        self.config["schedule"]["interval_minutes"] = int(self.interval_minutes.get())
        self.config["schedule"]["auto_publish"] = bool(self.auto_publish.get())
        save_config(self.config_path, self.config)
        self.log(f"Config saved: {self.config_path}")

    def _select_workspace(self) -> None:
        selected = filedialog.askdirectory(title="Select agent workspace")
        if selected:
            self.workspace_dir.set(selected)

    def _add_root(self) -> None:
        selected = filedialog.askdirectory(title="Select project root or disk")
        if selected:
            self.roots_list.insert(tk.END, selected)

    def _remove_root(self) -> None:
        for index in reversed(self.roots_list.curselection()):
            self.roots_list.delete(index)

    def _scan_clicked(self) -> None:
        self._save_from_ui()
        self._run_thread(self._scan_worker)

    def _standardize_clicked(self) -> None:
        candidate = self._selected_candidate()
        if not candidate:
            messagebox.showwarning(APP_NAME, "Select a project candidate first.")
            return
        self._save_from_ui()
        self._run_thread(lambda: self._standardize_worker(candidate))

    def _publish_clicked(self) -> None:
        candidate = self._selected_candidate()
        if not candidate:
            messagebox.showwarning(APP_NAME, "Select a project candidate first.")
            return
        self._save_from_ui()
        self._run_thread(lambda: self._publish_worker(candidate))

    def _scan_worker(self) -> None:
        self.log("Scanning started.")
        discoverer = ProjectDiscoverer(
            ignored_names=self.config["scan"].get("ignored_names", sorted(DEFAULT_IGNORED_NAMES)),
            max_depth=int(self.config["scan"].get("max_depth", 6)),
        )
        candidates = discoverer.discover(self.config["scan"].get("roots", []))
        self.candidates = candidates
        self.root.after(0, self._refresh_tree)
        self.log(f"Scanning finished. Candidates: {len(candidates)}")

    def _standardize_worker(self, candidate: ProjectCandidate) -> StandardizedPackage:
        workspace = Path(self.config["standardization"]["workspace_dir"]).expanduser()
        standardizer = Standardizer(workspace, self.config["scan"].get("ignored_names", sorted(DEFAULT_IGNORED_NAMES)))
        package = standardizer.standardize(candidate, bool(self.config["standardization"].get("apply_source_headers", False)))
        self.packages[candidate.fingerprint] = package
        self.log(f"Standardized package created: {package.package_dir}")
        return package

    def _publish_worker(self, candidate: ProjectCandidate) -> None:
        package = self.packages.get(candidate.fingerprint)
        if not package:
            package = self._standardize_worker(candidate)

        publisher = GitHubPublisher(
            repo_url=self.config["github"]["default_repository_url"],
            token=self.config["github"].get("token", "") or os.environ.get("GITHUB_TOKEN", "") or os.environ.get("GH_TOKEN", ""),
        )
        branch, message = publisher.publish(
            package=package,
            branch_prefix=self.config["github"].get("branch_prefix", "standardize"),
            target_directory=self.config["standardization"].get("target_directory", "standardized-projects"),
        )
        published = set(self.config.get("published_fingerprints", []))
        published.add(candidate.fingerprint)
        self.config["published_fingerprints"] = sorted(published)
        save_config(self.config_path, self.config)
        self.log(f"{message} Branch: {branch}")

    def _start_schedule(self) -> None:
        self._save_from_ui()
        if self.schedule_running:
            self.log("Schedule is already running.")
            return
        self.schedule_running = True
        self.log("Schedule started.")
        self._run_scheduled_cycle()

    def _stop_schedule(self) -> None:
        self.schedule_running = False
        self.log("Schedule stopped.")

    def _run_scheduled_cycle(self) -> None:
        if not self.schedule_running:
            return
        self._run_thread(self._scheduled_worker)
        delay_ms = max(int(self.interval_minutes.get()), 1) * 60 * 1000
        self.root.after(delay_ms, self._run_scheduled_cycle)

    def _scheduled_worker(self) -> None:
        self._scan_worker()
        if not self.config["schedule"].get("auto_publish"):
            self.log("Schedule scan completed. Auto publish is disabled.")
            return

        published = set(self.config.get("published_fingerprints", []))
        min_score = int(self.config["scan"].get("min_score", 25))
        for candidate in self.candidates:
            if candidate.score < min_score or candidate.fingerprint in published:
                continue
            if candidate.risks:
                self.log(f"Skipped by risks: {candidate.name} -> {', '.join(candidate.risks)}")
                continue
            self._publish_worker(candidate)

    def _refresh_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for index, candidate in enumerate(self.candidates):
            languages = ", ".join(f"{name}:{count}" for name, count in candidate.languages.items())
            risks = ", ".join(candidate.risks)
            self.tree.insert(
                "",
                tk.END,
                iid=str(index),
                values=(candidate.score, candidate.name, candidate.kind, languages, risks, candidate.path),
            )

    def _selected_candidate(self) -> ProjectCandidate | None:
        selected = self.tree.selection()
        if not selected:
            return None
        index = int(selected[0])
        if index < 0 or index >= len(self.candidates):
            return None
        return self.candidates[index]

    def _run_thread(self, target) -> None:
        def wrapper() -> None:
            try:
                target()
            except Exception as error:
                self.log(f"ERROR: {error}")
                self.root.after(0, lambda: messagebox.showerror(APP_NAME, str(error)))

        threading.Thread(target=wrapper, daemon=True).start()

    def log(self, message: str) -> None:
        timestamp = dt.datetime.now().strftime("%H:%M:%S")

        def append() -> None:
            self.log_text.insert(tk.END, f"[{timestamp}] {message}\n")
            self.log_text.see(tk.END)

        self.root.after(0, append)


def print_scan(config_path: Path) -> None:
    config = load_config(config_path)
    discoverer = ProjectDiscoverer(
        ignored_names=config["scan"].get("ignored_names", sorted(DEFAULT_IGNORED_NAMES)),
        max_depth=int(config["scan"].get("max_depth", 6)),
    )
    candidates = discoverer.discover(config["scan"].get("roots", []))
    print(json.dumps([dataclasses.asdict(candidate) for candidate in candidates], ensure_ascii=False, indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--config", default=str(default_config_path()), help="Path to local config JSON.")
    parser.add_argument("--scan", action="store_true", help="Run scan from CLI and print JSON.")
    args = parser.parse_args()

    config_path = Path(args.config).expanduser()
    if args.scan:
        print_scan(config_path)
        return 0

    root = tk.Tk()
    AgentGui(root, config_path)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
