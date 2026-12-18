"""Prepare an offline Forest Guard data migration. Never changes either installation."""
import argparse
import hashlib
import json
import re
import shutil
import sqlite3
from pathlib import Path

DB = "environment.sqlite3"

def quote(name):
    return '"' + name.replace('"', '""') + '"'

def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def readonly(path):
    c = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    c.execute("PRAGMA query_only=ON")
    c.execute("PRAGMA trusted_schema=OFF")
    return c

def check(c):
    if c.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("Database integrity check failed")

def snapshot(src, dst):
    with readonly(src) as a, sqlite3.connect(dst) as b:
        check(a)
        a.backup(b)
        check(b)

def tables(c):
    return {r[0] for r in c.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}

def merge_rows(primary, test, result):
    with sqlite3.connect(primary) as a, readonly(test) as b:
        a.execute("PRAGMA trusted_schema=OFF")
        a.execute("PRAGMA foreign_keys=ON")
        check(a)
        check(b)
        common = tables(a)
        for t in sorted(tables(b)):
            stats = {"added": 0, "identical": 0, "conflicts": 0}
            result["tables"][t] = stats
            if t not in common:
                result["issues"].append("Table requires schema review: " + t)
                continue
            q = quote(t)
            cols = a.execute("PRAGMA table_info(" + q + ")").fetchall()
            other = b.execute("PRAGMA table_info(" + q + ")").fetchall()
            if cols != other:
                result["issues"].append("Table requires schema review: " + t)
                continue
            keys = sorted((c[5], i) for i, c in enumerate(cols) if c[5])
            if not keys:
                if b.execute("SELECT COUNT(*) FROM " + q).fetchone()[0]:
                    result["issues"].append("Table lacks stable primary key: " + t)
                continue
            idx = [i for _, i in keys]
            where = " AND ".join(quote(cols[i][1]) + " IS ?" for i in idx)
            insert = "INSERT INTO " + q + " VALUES (" + ",".join("?" for _ in cols) + ")"
            for row in b.execute("SELECT * FROM " + q):
                values = tuple(row[i] for i in idx)
                if None in values:
                    stats["conflicts"] += 1
                    continue
                prev = a.execute("SELECT * FROM " + q + " WHERE " + where, values).fetchone()
                if prev is not None:
                    stats["identical" if prev == row else "conflicts"] += 1
                else:
                    try:
                        a.execute(insert, row)
                        stats["added"] += 1
                    except sqlite3.IntegrityError:
                        stats["conflicts"] += 1
        check(a)
        if a.execute("PRAGMA foreign_key_check").fetchone():
            result["issues"].append("Foreign key review required")
        a.commit()

def copy_evidence(src, dest, result, label):
    def copy_file(p):
        rel = p.relative_to(src)
        if p.is_symlink() or any(parent.is_symlink() for parent in p.parents if parent != src.parent):
            result["issues"].append(label + ": symbolic link skipped: " + rel.as_posix())
            return
        target = dest / rel
        if target.exists():
            if digest(target) != digest(p):
                result["issues"].append(label + ": evidence collision: " + rel.as_posix())
            else:
                result["files"]["identical"] += 1
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, target)
        if digest(p) != digest(target):
            raise OSError("Evidence copy failed hash verification")
        result["files"]["copied"] += 1

    captures = src / "captures"
    if captures.is_dir():
        if captures.is_symlink():
            result["issues"].append(label + ": captures is a symbolic link")
        else:
            for p in sorted(captures.rglob("*")):
                if p.is_symlink():
                    result["issues"].append(label + ": symbolic link in captures")
                elif p.is_file():
                    copy_file(p)
    archive = src / "flight_archive"
    if archive.is_dir():
        if archive.is_symlink():
            result["issues"].append(label + ": flight_archive is a symbolic link")
            return
        for d in sorted(archive.iterdir()):
            if not d.is_dir():
                continue  # Keep original production configuration, not test config.
            if d.is_symlink() or not re.fullmatch(r"[a-f0-9]{64}", d.name):
                result["issues"].append(label + ": unrecognized archive directory")
                continue
            raw, report = d / "original.bin", d / "report.json"
            if (not raw.is_file() or raw.is_symlink() or not report.is_file()
                    or report.is_symlink() or digest(raw) != d.name):
                result["issues"].append(label + ": invalid archive: " + d.name)
                continue
            try:
                if json.loads(report.read_text(encoding="utf-8")).get("id") != d.name:
                    raise ValueError("Report ID differs")
            except (ValueError, AttributeError, OSError):
                result["issues"].append(label + ": invalid report: " + d.name)
                continue
            copy_file(raw)
            copy_file(report)

def prepare(primary, test, output):
    primary, test, output = (Path(p).resolve() for p in (primary, test, output))
    if primary == test or primary in test.parents or test in primary.parents:
        raise ValueError("Use separate primary and test data directories")
    if any(p == output or p in output.parents or output in p.parents for p in (primary, test)):
        raise ValueError("Output must be outside both data directories")
    for p in (primary, test):
        if not (p / DB).is_file():
            raise FileNotFoundError(p / DB)
    output.mkdir(parents=True, exist_ok=False)
    snapshots = output / "snapshots"
    merged = output / "merged_data"
    snapshots.mkdir()
    merged.mkdir()
    snapshot(primary / DB, snapshots / "primary.sqlite3")
    snapshot(test / DB, snapshots / "test.sqlite3")
    shutil.copy2(snapshots / "primary.sqlite3", merged / DB)
    result = {"status": "STAGED_ONLY", "tables": {}, "files": {"copied": 0, "identical": 0},
              "issues": [], "not_migrated": ["settings", "credentials", "runtime state"],
              "requires_review": True}
    merge_rows(merged / DB, snapshots / "test.sqlite3", result)
    copy_evidence(primary, merged, result, "primary")
    copy_evidence(test, merged, result, "test")
    result["row_conflicts"] = sum(v["conflicts"] for v in result["tables"].values())
    result["status"] = "REVIEW_REQUIRED" if result["issues"] or result["row_conflicts"] else "STAGED_ONLY"
    (output / "migration_report.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--primary-data", required=True)
    p.add_argument("--test-data", required=True)
    p.add_argument("--output", required=True)
    args = p.parse_args()
    print(json.dumps(prepare(args.primary_data, args.test_data, args.output), indent=2))
