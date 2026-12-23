#!/usr/bin/env python3
"""Per-project skill stack helper.

Subcommands:
  detect  [--root DIR]              -> JSON: project stack signals + suggested queries
  search  <query> [--limit N]       -> JSON: skills.sh search results (parsed, deduped)
  grant   --map name=agent[,agent]  -> merge per-agent skill grants into .opencode/opencode.json
                                       + write .opencode/skill-stack.json manifest
  status  [--root DIR]              -> JSON: installed project skills, grants, manifest

Stdlib only. Never installs anything by itself: installation is done by the
skills CLI in an explicit, user-confirmed step.
"""

import argparse
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

# ---------------------------------------------------------------- detection --

# file -> (kind, label)
MARKER_FILES = {
    "go.mod": ("go", "Go module"),
    "package.json": ("ts", "Node/TypeScript package"),
    "tsconfig.json": ("ts", "TypeScript project"),
    "pyproject.toml": ("py", "Python project"),
    "requirements.txt": ("py", "Python project"),
    "Cargo.toml": ("rs", "Rust crate"),
    "Dockerfile": ("ops", "Docker"),
    "docker-compose.yml": ("ops", "Docker Compose"),
    "docker-compose.yaml": ("ops", "Docker Compose"),
    "Makefile": ("ops", "Makefile"),
    "AGENTS.md": ("docs", "AGENTS.md present"),
    "README.md": ("docs", "README present"),
}

# dependency token -> (ecosystem, friendly name, category)
DEPS = {
    # go
    "github.com/gin-gonic/gin": ("go", "Gin", "web"),
    "github.com/labstack/echo": ("go", "Echo", "web"),
    "github.com/gofiber/fiber": ("go", "Fiber", "web"),
    "github.com/go-chi/chi": ("go", "chi", "web"),
    "google.golang.org/grpc": ("go", "gRPC", "rpc"),
    "google.golang.org/protobuf": ("go", "Protobuf", "rpc"),
    "gorm.io/gorm": ("go", "GORM", "data"),
    "github.com/sqlc-dev/sqlc": ("go", "sqlc", "data"),
    "github.com/stretchr/testify": ("go", "testify", "testing"),
    "github.com/spf13/cobra": ("go", "Cobra", "cli"),
    "github.com/onsi/ginkgo": ("go", "Ginkgo", "testing"),
    "github.com/rs/zerolog": ("go", "zerolog", "observability"),
    # node / ts
    "react": ("ts", "React", "web"),
    "next": ("ts", "Next.js", "web"),
    "vue": ("ts", "Vue", "web"),
    "svelte": ("ts", "Svelte", "web"),
    "@angular/core": ("ts", "Angular", "web"),
    "express": ("ts", "Express", "web"),
    "fastify": ("ts", "Fastify", "web"),
    "@nestjs/core": ("ts", "NestJS", "web"),
    "@trpc/server": ("ts", "tRPC", "api"),
    "drizzle-orm": ("ts", "Drizzle", "data"),
    "prisma": ("ts", "Prisma", "data"),
    "typeorm": ("ts", "TypeORM", "data"),
    "tailwindcss": ("ts", "Tailwind", "design"),
    "@radix-ui/react": ("ts", "Radix UI", "design"),
    "shadcn": ("ts", "shadcn/ui", "design"),
    "storybook": ("ts", "Storybook", "design"),
    "vitest": ("ts", "Vitest", "testing"),
    "jest": ("ts", "Jest", "testing"),
    "@playwright/test": ("ts", "Playwright", "testing"),
    "cypress": ("ts", "Cypress", "testing"),
    "zod": ("ts", "Zod", "api"),
    "graphql": ("ts", "GraphQL", "api"),
    "@apollo/client": ("ts", "Apollo", "api"),
    "turbo": ("ts", "Turborepo", "ops"),
    "nx": ("ts", "Nx", "ops"),
    "pnpm": ("ts", "pnpm", "ops"),
    "openai": ("ts", "OpenAI SDK", "ai"),
    "ai": ("ts", "Vercel AI SDK", "ai"),
    # python
    "fastapi": ("py", "FastAPI", "web"),
    "django": ("py", "Django", "web"),
    "sqlalchemy": ("py", "SQLAlchemy", "data"),
    "pydantic": ("py", "Pydantic", "api"),
    "pytest": ("py", "pytest", "testing"),
}

# stack signal -> search queries
QUERY_MAP = {
    "go": ["golang", "go error handling", "go concurrency"],
    "go-testing": ["go testing", "golang test coverage"],
    "go-rpc": ["grpc protobuf", "grpc golang"],
    "go-data": ["postgres performance", "sql database design"],
    "ts": ["typescript best practices", "typescript advanced types"],
    "ts-testing": ["typescript testing", "playwright e2e"],
    "ts-web": ["react performance", "nextjs app router"],
    "ts-design": ["frontend design", "design system", "accessibility"],
    "ts-api": ["api design rest", "zod validation"],
    "py": ["python best practices", "pytest"],
    "rs": ["rust"],
    "ops": ["docker", "kubernetes", "terraform"],
    "docs": ["documentation and adrs", "technical writing"],
}

EXT_COUNTS = {
    ".go": "go",
    ".ts": "ts",
    ".tsx": "ts",
    ".js": "js",
    ".jsx": "js",
    ".py": "py",
    ".rs": "rs",
    ".sql": "sql",
}

SKIP_DIRS = {".git", "node_modules", "dist", "build", "vendor", ".venv", "venv",
             "target", ".next", ".slim", "coverage", "__pycache__"}


def _read(path, limit=400_000):
    try:
        return path.read_text(errors="ignore")[:limit]
    except Exception:
        return ""


def _count_ext(root):
    counts = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in filenames:
            ext = os.path.splitext(fn)[1]
            if ext in EXT_COUNTS:
                counts[EXT_COUNTS[ext]] = counts.get(EXT_COUNTS[ext], 0) + 1
    return counts


def _deps_from_json(root):
    pkg = root / "package.json"
    if not pkg.exists():
        return {}
    try:
        data = json.loads(_read(pkg) or "{}")
    except Exception:
        return {}
    deps = {}
    for field in ("dependencies", "devDependencies", "peerDependencies"):
        for name in (data.get(field) or {}):
            deps[name.lower()] = name
    return deps


def _deps_from_go_mod(root):
    gomod = root / "go.mod"
    if not gomod.exists():
        return {}
    text = _read(gomod)
    return {m.lower(): m for m in re.findall(r"^\s+([\w./\-]+\.[\w./\-]+)\s+v", text, re.M)}


def detect(root):
    root = pathlib.Path(root).resolve()
    signals, frameworks, categories = [], [], set()

    for name, (kind, label) in MARKER_FILES.items():
        if (root / name).exists():
            signals.append(label)

    pkg_deps = _deps_from_json(root)
    go_deps = _deps_from_go_mod(root)

    for table in (pkg_deps, go_deps):
        for token, (eco, name, cat) in DEPS.items():
            if token.lower() in table:
                if name not in frameworks:
                    frameworks.append(name)
                categories.add(cat)

    ext = _count_ext(root)
    langs = {k: v for k, v in ext.items() if v >= 3}

    queries = []
    if "go" in langs or (root / "go.mod").exists():
        queries += QUERY_MAP["go"]
        if "testing" in categories:
            queries += QUERY_MAP["go-testing"]
        if "rpc" in categories:
            queries += QUERY_MAP["go-rpc"]
        if "data" in categories:
            queries += QUERY_MAP["go-data"]
    if "ts" in langs or (root / "tsconfig.json").exists():
        queries += QUERY_MAP["ts"]
        if "testing" in categories:
            queries += QUERY_MAP["ts-testing"]
        if "web" in categories:
            queries += QUERY_MAP["ts-web"]
        if "design" in categories:
            queries += QUERY_MAP["ts-design"]
        if "api" in categories:
            queries += QUERY_MAP["ts-api"]
    if "py" in langs:
        queries += QUERY_MAP["py"]
    if "rs" in langs:
        queries += QUERY_MAP["rs"]
    if (root / "Dockerfile").exists() or (root / "docker-compose.yml").exists() \
            or (root / "docker-compose.yaml").exists() or list(root.glob("*.tf")) \
            or (root / "k8s").is_dir() or (root / "helm").is_dir():
        queries += QUERY_MAP["ops"]
    if (root / "AGENTS.md").exists() or (root / "docs").is_dir() or (root / "adr").is_dir():
        queries += QUERY_MAP["docs"]

    # de-dupe, keep order, cap
    seen, ordered = set(), []
    for q in queries:
        if q.lower() not in seen:
            seen.add(q.lower())
            ordered.append(q)

    return {
        "root": str(root),
        "languages": langs,
        "frameworks": frameworks,
        "categories": sorted(categories),
        "signals": signals,
        "suggested_queries": ordered[:10],
    }


# ------------------------------------------------------------------ search --

RESULT_RE = re.compile(r"^([\w.\-]+/[\w.\-]+)@([\w.\-]+)\s+([\d.]+)([KMB]?)\s+installs", re.M)
URL_RE = re.compile(r"https://skills\.sh/([\w.\-/]+)")


def _to_int(num, suffix):
    n = float(num)
    return int(n * {"": 1, "K": 1_000, "M": 1_000_000, "B": 1_000_000_000}[suffix or ""])


def search(query, limit=15):
    if not shutil.which("npx"):
        return {"query": query, "error": "npx not found", "results": []}
    try:
        proc = subprocess.run(
            ["npx", "-y", "skills", "find", query],
            capture_output=True, text=True, timeout=180,
        )
    except subprocess.TimeoutExpired:
        return {"query": query, "error": "search timed out", "results": []}

    out = proc.stdout + proc.stderr
    results, seen = [], set()
    for m in RESULT_RE.finditer(out):
        owner_repo, skill, num, suffix = m.group(1), m.group(2), m.group(3), m.group(4)
        key = f"{owner_repo}@{skill}"
        if key in seen:
            continue
        seen.add(key)
        results.append({
            "source": key,
            "repo": owner_repo,
            "skill": skill,
            "installs": _to_int(num, suffix),
            "installs_display": f"{num}{suffix}",
            "url": f"https://skills.sh/{owner_repo}/{skill}",
        })
    results.sort(key=lambda r: -r["installs"])
    return {"query": query, "results": results[:limit]}


# ------------------------------------------------------------------- grant --

SCHEMA = "https://opencode.ai/config.json"


def _rule(name, effect="allow"):
    return {"action": "skill", "resource": name, "effect": effect}


def _merge_grants(cfg, mapping):
    changed = []
    agents = cfg.setdefault("agents", {})
    for skill, lane_list in mapping.items():
        for lane in lane_list:
            rules = agents.setdefault(lane, {}).setdefault("permissions", [])
            if not isinstance(rules, list):
                continue
            if not any(r.get("action") == "skill" and r.get("resource") == skill for r in rules):
                rules.append(_rule(skill))
                changed.append(f"{lane} += {skill}")
    return changed


def grant(root, mapping, manifest_entries=None):
    root = pathlib.Path(root).resolve()
    cfg_dir = root / ".opencode"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = cfg_dir / "opencode.json"

    cfg = {}
    if cfg_path.exists():
        try:
            cfg = json.loads(_read(cfg_path)) or {}
        except Exception as exc:
            raise SystemExit(f"refusing to touch unparseable {cfg_path}: {exc}")
    cfg.setdefault("$schema", SCHEMA)

    changed = _merge_grants(cfg, mapping)

    manifest_path = cfg_dir / "skill-stack.json"
    manifest = {}
    if manifest_path.exists():
        try:
            manifest = json.loads(_read(manifest_path)) or {}
        except Exception:
            manifest = {}
    manifest.setdefault("schema", 1)
    skills = manifest.setdefault("skills", {})
    for entry in manifest_entries or []:
        name = entry.get("skill")
        if not name:
            continue
        prev = skills.get(name, {})
        prev.update({k: v for k, v in entry.items() if v is not None})
        skills[name] = prev
    for name, lanes in mapping.items():
        prev = skills.setdefault(name, {"skill": name})
        prev["agents"] = sorted(set(prev.get("agents", []) + lanes))

    import datetime
    manifest["updatedAt"] = datetime.datetime.now(datetime.timezone.utc).isoformat()

    tmp = cfg_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n")
    tmp.replace(cfg_path)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")

    return {"config": str(cfg_path), "manifest": str(manifest_path), "changes": changed}


# ------------------------------------------------------------------ status --

def status(root):
    root = pathlib.Path(root).resolve()
    installed = {}
    for base in (root / ".agents" / "skills", root / ".opencode" / "skills"):
        if base.is_dir():
            for d in sorted(base.iterdir()):
                if (d / "SKILL.md").exists():
                    installed.setdefault(d.name, []).append(str(d))
    grants = {}
    cfg_path = root / ".opencode" / "opencode.json"
    if cfg_path.exists():
        try:
            cfg = json.loads(_read(cfg_path)) or {}
        except Exception:
            cfg = {}
        for lane, spec in (cfg.get("agents") or {}).items():
            for r in (spec.get("permissions") or []):
                if r.get("action") == "skill":
                    grants.setdefault(r.get("resource"), []).append(lane)
    manifest_path = root / ".opencode" / "skill-stack.json"
    manifest = {}
    if manifest_path.exists():
        try:
            manifest = json.loads(_read(manifest_path)) or {}
        except Exception:
            manifest = {}
    return {
        "root": str(root),
        "installed_skills": installed,
        "grants": grants,
        "manifest": manifest.get("skills", {}),
        "lockfile": str(root / "skills-lock.json") if (root / "skills-lock.json").exists() else None,
    }


# -------------------------------------------------------------------- main --

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("detect")
    p.add_argument("--root", default=".")

    p = sub.add_parser("search")
    p.add_argument("query")
    p.add_argument("--limit", type=int, default=15)

    p = sub.add_parser("grant")
    p.add_argument("--root", default=".")
    p.add_argument("--map", action="append", default=[],
                   help="skill=agent[,agent] (repeatable)")
    p.add_argument("--entry", action="append", default=[],
                   help="JSON metadata object for the manifest (repeatable)")

    p = sub.add_parser("status")
    p.add_argument("--root", default=".")

    args = ap.parse_args()

    if args.cmd == "detect":
        print(json.dumps(detect(args.root), indent=2))
    elif args.cmd == "search":
        print(json.dumps(search(args.query, args.limit), indent=2))
    elif args.cmd == "grant":
        mapping, entries = {}, []
        for m in args.map:
            if "=" not in m:
                raise SystemExit(f"bad --map {m!r}; expected skill=agent[,agent]")
            skill, lanes = m.split("=", 1)
            mapping[skill.strip()] = [x.strip() for x in lanes.split(",") if x.strip()]
        for e in args.entry:
            entries.append(json.loads(e))
        print(json.dumps(grant(args.root, mapping, entries), indent=2))
    elif args.cmd == "status":
        print(json.dumps(status(args.root), indent=2))


if __name__ == "__main__":
    sys.exit(main())
