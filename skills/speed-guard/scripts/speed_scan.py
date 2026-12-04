#!/usr/bin/env python3
"""speed_scan.py - read-only heuristic performance scan for the speed-guard skill.

Walks a project folder and prints a markdown list of *candidates* (file:line)
for the four speed-guard stations (database, server, network, browser). Every hit is a lead: open the file and confirm
before reporting it as a finding. Python 3.8+, standard library only. It never
modifies, uploads or executes anything in the project.

Usage:
  python speed_scan.py <project-root> [--max N] [--dialect auto|postgres|mysql]
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

SKIP_DIRS = {
    "node_modules", ".git", "vendor", "dist", "build", ".next", "out", "coverage",
    "storage", ".venv", "venv", "__pycache__", ".nuxt", ".output", ".svelte-kit",
    ".turbo", ".cache", "bootstrap",
}
CODE_EXT = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte", ".php", ".py"}
MARKUP_EXT = {".html", ".htm", ".php", ".jsx", ".tsx", ".vue", ".svelte", ".astro"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".avif", ".tif", ".tiff"}
FONT_EXT = {".ttf", ".otf", ".woff", ".woff2", ".eot"}
MAX_TEXT_BYTES = 1_000_000

findings: dict[str, list[str]] = defaultdict(list)

TITLES = {
    "fk": "Station 1 (database): FK-like columns with no index",
    "loop": "Station 1 (database): query inside a loop (possible N+1)",
    "star": "Station 1 (database): select * / all columns",
    "nolimit": "Station 2 (server): list query without a visible limit",
    "img_tag": "Station 4 (browser): <img> missing lazy-loading or width/height",
    "img_file": "Station 3 (network): heavy or legacy-format image files",
    "font": "Station 4 (browser): fonts",
    "script": "Station 4 (browser): render-blocking scripts / heavy JS files",
}


def add(kind: str, path: Path, line: int | None, msg: str, root: Path) -> None:
    rel = path.relative_to(root).as_posix()
    loc = f"{rel}:{line}" if line else rel
    findings[kind].append(f"`{loc}`: {msg}")


def line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def walk(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for f in filenames:
            yield Path(dirpath) / f


def read(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_TEXT_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None


def detect_dialect(root: Path) -> str:
    if (root / "supabase").is_dir() or (root / "prisma").is_dir():
        schema = root / "prisma" / "schema.prisma"
        if schema.is_file() and "mysql" in (read(schema) or ""):
            return "mysql"
        return "postgres"
    for name in ("composer.json", "package.json", ".env.example"):
        t = (read(root / name) or "").lower() if (root / name).is_file() else ""
        if "pgsql" in t or '"pg"' in t or "postgres" in t:
            return "postgres"
        if "mysql" in t or "mariadb" in t or "laravel" in t:
            return "mysql"
    return "unknown"


# ---------------------------------------------------------------- area 1: FK indexes
IDENT = r"[`\"\[]?(\w+)[`\"\]]?"
CREATE_TABLE = re.compile(r"create\s+table\s+(?:if\s+not\s+exists\s+)?(?:\w+\.)?" + IDENT + r"\s*\(", re.I)
CREATE_INDEX = re.compile(r"create\s+(?:unique\s+)?index\s+(?:concurrently\s+)?(?:if\s+not\s+exists\s+)?\S*\s+on\s+(?:only\s+)?(?:\w+\.)?" + IDENT + r"[^(]*\(([^)]*)\)", re.I)
ALTER_INDEX = re.compile(r"alter\s+table\s+(?:\w+\.)?" + IDENT + r"\s+add\s+(?:unique\s+|primary\s+)?(?:index|key|constraint\s+\S+\s+(?:unique|primary\s+key))\s*\S*\s*\(([^)]*)\)", re.I)
ALTER_FK = re.compile(r"alter\s+table\s+(?:\w+\.)?" + IDENT + r"\s+add\s+(?:constraint\s+\S+\s+)?foreign\s+key\s*\(([^)]*)\)", re.I)


def first_col(cols: str) -> str:
    c = cols.split(",")[0].strip().strip('`"[]').split()[0] if cols.strip() else ""
    return c.lower()


def table_body(text: str, start: int) -> tuple[str, int]:
    depth, i = 1, start
    while i < len(text) and depth:
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
        i += 1
    return text[start:i - 1], i


def scan_sql_fk(files: list[Path], root: Path, dialect: str) -> None:
    columns: dict[str, list[tuple[str, Path, int]]] = defaultdict(list)
    indexed: dict[str, set[str]] = defaultdict(set)
    for p in files:
        text = read(p) or ""
        for m in CREATE_TABLE.finditer(text):
            table = m.group(1).lower()
            body, _ = table_body(text, m.end())
            for raw in re.split(r",\s*\n", body):
                ln = raw.strip()
                low = ln.lower()
                im = re.match(r"(?:unique\s+|primary\s+)?(?:key|index|unique|primary\s+key|constraint\s+\S+\s+(?:unique|primary\s+key))\s*\S*\s*\(([^)]*)\)", low)
                if im:
                    indexed[table].add(first_col(im.group(1)))
                    continue
                fm = re.match(r"(?:constraint\s+\S+\s+)?foreign\s+key\s*\(([^)]*)\)", low)
                if fm:
                    if dialect == "mysql":
                        indexed[table].add(first_col(fm.group(1)))
                    continue
                cm = re.match(r"[`\"\[]?(\w+)[`\"\]]?\s+\w+", ln)
                if not cm:
                    continue
                col = cm.group(1).lower()
                if "primary key" in low or re.search(r"\bunique\b", low):
                    indexed[table].add(col)
                if col.endswith("_id"):
                    # note: MySQL < 9.0 ignores inline column REFERENCES, so it is not counted as an index
                    pos = text.find(raw.strip(), m.end())
                    columns[table].append((col, p, line_of(text, pos) if pos >= 0 else line_of(text, m.start())))
        for m in CREATE_INDEX.finditer(text):
            indexed[m.group(1).lower()].add(first_col(m.group(2)))
        for m in ALTER_INDEX.finditer(text):
            indexed[m.group(1).lower()].add(first_col(m.group(2)))
        if dialect == "mysql":
            for m in ALTER_FK.finditer(text):
                indexed[m.group(1).lower()].add(first_col(m.group(2)))
    for table, cols in columns.items():
        for col, p, ln in cols:
            if col not in indexed[table]:
                add("fk", p, ln, f"`{table}.{col}` is not the leading column of any index found", root)


LARAVEL_CREATE = re.compile(r"Schema::(?:create|table)\(\s*['\"](\w+)['\"]")


def scan_laravel_fk(files: list[Path], root: Path) -> None:
    columns: dict[str, list[tuple[str, Path, int]]] = defaultdict(list)
    indexed: dict[str, set[str]] = defaultdict(set)
    for p in files:
        text = read(p) or ""
        blocks = list(LARAVEL_CREATE.finditer(text))
        for i, m in enumerate(blocks):
            table = m.group(1).lower()
            end = blocks[i + 1].start() if i + 1 < len(blocks) else len(text)
            seg = text[m.end():end]
            for cm in re.finditer(r"\$table->(\w+)\(\s*['\"](\w+)['\"][^;]*;", seg):
                method, col, stmt = cm.group(1), cm.group(2).lower(), cm.group(0)
                if method in ("foreignId", "foreignIdFor", "foreignUuid", "foreignUlid") and "constrained" in stmt:
                    indexed[table].add(col)
                elif method == "foreign":
                    indexed[table].add(col)
                elif re.search(r"->(index|unique|primary)\(", stmt):
                    indexed[table].add(col)
                if col.endswith("_id"):
                    columns[table].append((col, p, line_of(text, m.end() + cm.start())))
            for im in re.finditer(r"\$table->(?:index|unique|primary)\(\s*\[?\s*['\"](\w+)['\"]", seg):
                indexed[table].add(im.group(1).lower())
            for im in re.finditer(r"\$table->morphs\(\s*['\"](\w+)['\"]", seg):
                indexed[table].add(im.group(1).lower() + "_type")
    for table, cols in columns.items():
        for col, p, ln in cols:
            if col not in indexed[table]:
                add("fk", p, ln, f"`{table}.{col}` has no index or FK constraint in migrations", root)


# ---------------------------------------------------------------- areas 1-2: queries
LOOP_START = re.compile(r"^(\s*)(?:.*\b(?:for|foreach|while)\s*\(|.*\.(?:map|forEach)\(\s*(?:async\s*)?\(?)")
DB_CALL = re.compile(r"\.from\(\s*['\"]|->query\(|->prepare\(|->execute\(|\bprisma\.\w+\.|\bDB::|::find\(|::where\(|\bmysqli_query\(|\bpg_query\(|\$wpdb->|\bdb\.(?:select|query)\(|await\s+fetch\(")
SQL_STR = re.compile(r"(['\"`])\s*(select\s(?:(?!\1).){1,1600}?\sfrom\s(?:(?!\1).){0,1600}?)\1", re.I | re.S)


def chain_text(text: str, start: int) -> str:
    """Method chain from start: the rest of the line plus following lines that begin with '.'."""
    out = []
    for k, ln in enumerate(text[start:start + 1500].split("\n")):
        if k and not ln.lstrip().startswith((".", ")")):
            break
        out.append(ln.split(";", 1)[0])
        if ";" in ln:
            break
    return "\n".join(out)


def scan_code(p: Path, text: str, root: Path) -> None:
    lines = text.split("\n")
    # queries inside loops (indentation based, 30-line window)
    for i, ln in enumerate(lines):
        m = LOOP_START.match(ln)
        if not m or ln.strip().startswith(("//", "#", "*")):
            continue
        indent = len(m.group(1).expandtabs(4))
        for j in range(i + 1, min(i + 31, len(lines))):
            nxt = lines[j]
            if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= indent and not nxt.strip().startswith(("}", ")", "]")):
                break
            if DB_CALL.search(nxt):
                add("loop", p, j + 1, f"DB/API call inside the loop that starts on line {i + 1}", root)
                break
    # supabase-js chains
    for m in re.finditer(r"\.from\(\s*['\"](\w+)['\"]\s*\)", text):
        chain = chain_text(text, m.end())
        if ".select(" not in chain:
            continue
        ln = line_of(text, m.start())
        if re.search(r"\.select\(\s*(['\"`])\*\1|\.select\(\s*\)", chain):
            add("star", p, ln, f"`{m.group(1)}`: select * (list only the columns the view shows)", root)
        if not re.search(r"\.(limit|range|single|maybeSingle)\(|head:\s*true|\.eq\(\s*['\"]id['\"]", chain):
            add("nolimit", p, ln, f"`{m.group(1)}`: select without .limit()/.range()", root)
    # prisma findMany
    for m in re.finditer(r"\.findMany\(", text):
        if "take:" not in text[m.end():m.end() + 500].split(");")[0]:
            add("nolimit", p, line_of(text, m.start()), "findMany without take:", root)
    # Eloquent
    for m in re.finditer(r"\b[A-Z]\w*::all\(\)", text):
        add("nolimit", p, line_of(text, m.start()), "Model::all() loads the whole table", root)
    for m in re.finditer(r"->get\(\)", text):
        stmt = text[max(0, text.rfind(";", 0, m.start()) + 1):m.start()]
        if ("::" in stmt or "DB::" in stmt) and not re.search(r"->(limit|take|first|find|paginate|simplePaginate|cursorPaginate|chunk)\(|->where\(\s*['\"]id['\"]", stmt):
            add("nolimit", p, line_of(text, m.start()), "query ->get() without limit/take/paginate", root)
    # raw SQL strings
    for m in SQL_STR.finditer(text):
        sql = m.group(2)
        low = " ".join(sql.lower().split())
        ln = line_of(text, m.start())
        if re.search(r"select\s+(?:\w+\.)?\*\s", low):
            add("star", p, ln, "SELECT * in SQL string", root)
        if " limit " not in f" {low} " and not re.search(r"count\(|sum\(|avg\(|max\(|min\(|where\s+(?:\w+\.)?id\s*=|for update|limit\s*\?", low):
            add("nolimit", p, ln, "SELECT without LIMIT (check it returns a bounded set)", root)


# ---------------------------------------------------------------- areas 3 & 6: markup
def scan_markup(p: Path, text: str, root: Path) -> None:
    for m in re.finditer(r"<img\b[^>]*>", text, re.I | re.S):
        tag = m.group(0).lower()
        missing = []
        if "loading=" not in tag and "fetchpriority" not in tag:
            missing.append("loading=\"lazy\" (or fetchpriority=\"high\" if it is the LCP image)")
        if not ("width=" in tag and "height=" in tag) and "aspect-ratio" not in tag:
            missing.append("width/height")
        if missing:
            add("img_tag", p, line_of(text, m.start()), "missing " + " and ".join(missing), root)
    head = re.search(r"<head\b.*?</head>", text, re.I | re.S)
    if head:
        for m in re.finditer(r"<script\b[^>]*\bsrc=[^>]*>", head.group(0), re.I):
            tag = m.group(0).lower()
            if not re.search(r"\b(defer|async)\b|type=['\"]module", tag):
                add("script", p, line_of(text, head.start() + m.start()), "render-blocking <script src> in <head> (add defer)", root)
    for m in re.finditer(r"fonts\.googleapis\.com/css2?\?[^\"'>\s]*", text, re.I):
        url = m.group(0)
        if "display=" not in url:
            add("font", p, line_of(text, m.start()), "Google Fonts URL without &display=swap", root)
        weights = re.findall(r"wght@([\d;.,]+)", url)
        n = sum(len(re.split(r"[;,]", w)) for w in weights)
        if n > 4:
            add("font", p, line_of(text, m.start()), f"{n} font weights requested (load only the ones used)", root)


def scan_assets(p: Path, root: Path) -> None:
    ext = p.suffix.lower()
    try:
        size = p.stat().st_size
    except OSError:
        return
    kb = size // 1024
    if ext in IMG_EXT:
        if kb > 300:
            add("img_file", p, None, f"{kb} KB image (target: hero < 250 KB, card < 60 KB)", root)
        elif ext in {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"} and kb > 100:
            add("img_file", p, None, f"{kb} KB {ext} (consider WebP)", root)
    elif ext in FONT_EXT and ext != ".woff2":
        add("font", p, None, f"{ext} font file ({kb} KB): serve woff2", root)
    elif ext in {".js", ".mjs"} and kb > 500 and ".min." not in p.name:
        add("script", p, None, f"{kb} KB unminified JS file served as-is?", root)
    elif ext in {".js", ".mjs"} and kb > 800:
        add("script", p, None, f"{kb} KB JS file (split or lazy-load)", root)


def main() -> int:
    ap = argparse.ArgumentParser(description="Read-only heuristic performance scan (speed-guard skill).")
    ap.add_argument("root", help="project root folder")
    ap.add_argument("--max", type=int, default=40, help="max hits printed per check (default 40)")
    ap.add_argument("--dialect", choices=["auto", "postgres", "mysql"], default="auto",
                    help="SQL dialect for FK index rules (MySQL/InnoDB auto-indexes FK constraints; Postgres does not)")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass
    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"not a folder: {root}", file=sys.stderr)
        return 2
    dialect = detect_dialect(root) if args.dialect == "auto" else args.dialect

    sql_files, laravel_files, n_files = [], [], 0
    for p in walk(root):
        n_files += 1
        ext = p.suffix.lower()
        scan_assets(p, root)
        if ext == ".sql":
            sql_files.append(p)
            continue
        if ext not in CODE_EXT and ext not in MARKUP_EXT:
            continue
        text = read(p)
        if text is None:
            continue
        if ext == ".php" and "Schema::" in text and "migrations" in p.as_posix():
            laravel_files.append(p)
            continue
        if ext in CODE_EXT:
            scan_code(p, text, root)
        if ext in MARKUP_EXT:
            scan_markup(p, text, root)
    scan_sql_fk(sql_files, root, dialect)
    scan_laravel_fk(laravel_files, root)

    print(f"# speed_scan: {root.name}\n")
    print(f"- Files walked: {n_files} (skipped: {', '.join(sorted(SKIP_DIRS))})")
    print(f"- SQL dialect for FK rules: {dialect}")
    print("- These are **candidates**. Open each one and confirm before reporting it.\n")
    total = 0
    for kind, title in TITLES.items():
        hits = findings.get(kind, [])
        total += len(hits)
        print(f"## {title} ({len(hits)})")
        if not hits:
            print("- none found\n")
            continue
        for h in hits[: args.max]:
            print(f"- {h}")
        if len(hits) > args.max:
            print(f"- … +{len(hits) - args.max} more (use --max)")
        print()
    print("## Not checked by this script")
    print("- Caching strategy, loading/empty/error states, waterfalls, Prisma/Drizzle schema indexes, RLS policies,")
    print("  real query plans (run EXPLAIN) and real page weight (run Lighthouse). Review those by reading the code.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
