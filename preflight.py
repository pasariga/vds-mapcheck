"""A narrow, versioned Playwright blob preflight, not a test result merger."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import zipfile

LABEL = re.compile(r"[a-z][a-z0-9-]{0,31}\Z")
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")
SHA = re.compile(r"[0-9a-f]{40}\Z")
DECIMAL = re.compile(r"[1-9][0-9]{0,19}\Z")
LIMIT = 65536


class PreflightError(ValueError):
    pass


def integer(v, label):
    if type(v) is int:
        v = str(v)
    if not isinstance(v, str) or not DECIMAL.fullmatch(v):
        raise PreflightError(f"{label} must be a positive decimal integer")
    return int(v)


def slot(v):
    if not isinstance(v, str) or not LABEL.fullmatch(v):
        raise PreflightError("invalid slot name")
    return v


def context(env):
    repo, sha = env["GITHUB_REPOSITORY"], env["GITHUB_SHA"]
    if not REPO.fullmatch(repo) or not SHA.fullmatch(sha):
        raise PreflightError("invalid GitHub repository or SHA")
    return {
        "repository": repo, "sha": sha,
        "run_id": integer(env["GITHUB_RUN_ID"], "run ID"),
    }, integer(env["GITHUB_RUN_ATTEMPT"], "GitHub attempt")


def read_json(path):
    with path.open("rb") as file:
        data = file.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise PreflightError(f"{path.name} is too long")
    return json.loads(data, object_pairs_hook=unique_keys)


def unique_keys(items):
    obj = dict(items)
    if len(obj) != len(items):
        raise PreflightError("duplicate JSON key")
    return obj


def check_shard(v):
    if v is None:
        return None
    if not isinstance(v, dict) or set(v) != {"current", "total"}:
        raise PreflightError("invalid shard coordinate")
    if type(v["current"]) is not int or type(v["total"]) is not int:
        raise PreflightError("invalid shard coordinate types")
    current = integer(v["current"], "shard current")
    total = integer(v["total"], "shard total")
    if not current <= total <= 256:
        raise PreflightError("shard coordinate out of range")
    return {"current": current, "total": total}


def blob_shard(path):
    with zipfile.ZipFile(path) as bundle:
        if bundle.namelist().count("report.jsonl") != 1:
            raise PreflightError(f"{path.name}: need exactly one report.jsonl")
        with bundle.open("report.jsonl") as file:
            data = file.readline(LIMIT + 1)
    if len(data) > LIMIT:
        raise PreflightError(f"{path.name}: blob header is too long")
    row = json.loads(data, object_pairs_hook=unique_keys)
    if not isinstance(row, dict) or row.get("method") != "onBlobReportMetadata":
        raise PreflightError(f"{path.name}: missing metadata header")
    p = row.get("params")
    if not isinstance(p, dict) or type(p.get("version")) is not int or p["version"] != 2:
        raise PreflightError(f"{path.name}: only Playwright blob metadata v2 is supported")
    return check_shard(p.get("shard"))


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def write_new(out, writer):
    if out.exists() or out.is_symlink():
        raise PreflightError(f"output already exists: {out}")
    with tempfile.TemporaryDirectory(prefix=".preflight-", dir=out.parent) as d:
        temp = Path(d) / "output"
        temp.mkdir()
        writer(temp)
        temp.rename(out)


def seal(input_dir, out, label, env):
    ctx, attempt = context(env)
    label = slot(label)
    source = list(input_dir.glob("*.zip"))
    if len(source) != 1 or not source[0].is_file():
        raise PreflightError("producer must supply exactly one Playwright blob ZIP")
    def writer(directory):
        archive = directory / "blob.zip"
        shutil.copyfile(source[0], archive)
        receipt = {
            "schema": "playwright-shard-receipt/v1", **ctx, "attempt": attempt,
            "slot": label, "shard": blob_shard(archive),
            "blob_sha256": digest(archive),
        }
        (directory / "receipt.json").write_text(json.dumps(receipt, sort_keys=True) + "\n")
    write_new(out, writer)


def plan_entries(data, current):
    if not isinstance(data, list) or not 1 <= len(data) <= 257:
        raise PreflightError("plan must be a nonempty list of <=257 slots")
    slots, ids, coordinates = set(), set(), []
    out = {}
    for item in data:
        if not isinstance(item, dict) or set(item) != {"slot", "artifact_id", "attempt", "shard"}:
            raise PreflightError("each slot must declare slot, artifact_id, attempt, and shard")
        label = slot(item["slot"])
        id_ = integer(item["artifact_id"], f"{label} artifact ID")
        attempt = integer(item["attempt"], f"{label} attempt")
        shard = check_shard(item["shard"])
        if label in slots or id_ in ids or attempt > current:
            raise PreflightError(f"{label}: duplicate slot/ID or future attempt")
        slots.add(label)
        ids.add(id_)
        coordinates.append(shard)
        out[label] = (id_, attempt, shard)
    sharded = [s for s in coordinates if s is not None]
    if not sharded or coordinates.count(None) > 1:
        raise PreflightError("plan needs one full shard set and at most one unsharded blob")
    total = sharded[0]["total"]
    if (sorted((s["current"], s["total"]) for s in sharded)
            != [(n, total) for n in range(1, total + 1)]):
        raise PreflightError("plan must declare every shard coordinate exactly once")
    return out


def prepare(plan, downloaded, out, env):
    ctx, attempt = context(env)
    entries = plan_entries(read_json(plan), attempt)
    if set(p.name for p in downloaded.iterdir()) != set(entries):
        raise PreflightError("downloaded directories do not exactly match expected slots")

    def writer(directory):
        for label, (artifact_id, origin_attempt, expected_shard) in sorted(entries.items()):
            folder = downloaded / label
            if not folder.is_dir() or set(p.name for p in folder.iterdir()) != {"receipt.json", "blob.zip"}:
                raise PreflightError(f"{label}: need exactly receipt.json and blob.zip")
            receipt = read_json(folder / "receipt.json")
            archive = directory / f"{label}.zip"
            shutil.copyfile(folder / "blob.zip", archive)
            expected_receipt = {
                "schema": "playwright-shard-receipt/v1", **ctx,
                "attempt": origin_attempt, "slot": label,
                "shard": expected_shard, "blob_sha256": digest(archive),
            }
            if (not isinstance(receipt, dict) or json.dumps(receipt, sort_keys=True)
                    != json.dumps(expected_receipt, sort_keys=True)):
                raise PreflightError(f"{label}: receipt mismatch (expected artifact ID {artifact_id})")
            if blob_shard(archive) != expected_shard:
                raise PreflightError(f"{label}: wrong Playwright shard coordinate")
    write_new(out, writer)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    p = sub.add_parser("seal", help="create the two producer artifact files")
    p.add_argument("--slot", required=True)
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("prepare", help="preflight with an explicit slot-to-job-output binding")
    p.add_argument("--plan", type=Path, required=True)
    p.add_argument("--downloads", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = parser.parse_args()
    try:
        if a.mode == "seal":
            seal(a.input, a.out, a.slot, os.environ)
        else:
            prepare(a.plan, a.downloads, a.out, os.environ)
    except (OSError, KeyError, RuntimeError, zipfile.BadZipFile, ValueError) as exc:
        parser.exit(2, f"preflight: {exc}\n")


if __name__ == "__main__":
    main()
