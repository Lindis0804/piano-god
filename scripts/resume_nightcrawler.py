"""Resume the custom catalog on agent-dev. Run without --upload to audit only."""
import argparse
import csv
import hashlib
import json
import os
import subprocess
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
CUSTOM = ROOT / "data/crawler/custom"
LOG = ROOT / "data/push_s3_log.json"
SHEETS = CUSTOM.parent / "sheet_manifest.csv"
BUCKET = "piano-midi"
ASAP = "fosfrancesco/asap-dataset"
REF = "afc815c75c42e83a79c03feb6da8a35e77d4c6b8"
BATIK = "huispaty/batik_plays_mozart"


def digest(body):
    return hashlib.sha256(body).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def local(name):
    path = (ROOT / name).resolve()
    if not path.is_relative_to(CUSTOM.resolve()) or len(path.relative_to(CUSTOM).parts) != 3:
        raise ValueError(name)
    return path


def pair(archive, midi_path, xml_path, row, repo, ref):
    prefix = archive.namelist()[0].split("/")[0] + "/"
    midi = local(row["midi_file"])
    dest = midi.with_suffix(".musicxml")
    if digest(midi.read_bytes()) != row["sha256"]:
        raise ValueError(midi)
    if digest(archive.read(prefix + midi_path)) != row["sha256"]:
        raise ValueError(midi_path)
    data = archive.read(prefix + xml_path)
    if b"<!ENTITY" in data or len(data) > 50_000_000:
        raise ValueError(xml_path)
    tree = ET.fromstring(data)
    if tree.tag not in ("score-partwise", "score-timewise") or tree.find(".//note") is None:
        raise ValueError(xml_path)
    if dest.exists():
        if dest.read_bytes() != data:
            raise FileExistsError(dest)
    else:
        with dest.open("xb") as out:
            out.write(data)
    return dict(midi_file=row["midi_file"], midi_sha256=row["sha256"],
                sheet_file=dest.relative_to(ROOT).as_posix(), sheet_sha256=digest(data),
                source_dataset=row["source_dataset"],
                source_url=f"https://raw.githubusercontent.com/{repo}/{ref}/" + urllib.parse.quote(xml_path),
                license=row["license"], status="paired")


def fetch_sheets(catalog):
    entries = {r["midi_file"]: r for r in rows(SHEETS)}
    sources = {r["midi_score"]: r["xml_score"] for r in rows(CUSTOM / "_metadata/asap-dataset/metadata.csv")}
    rejected = 0
    for group, repo, ref in [("ASAP", ASAP, REF), ("Batik plays Mozart", BATIK, "HEAD")]:
        try:
            with TemporaryDirectory() as folder:
                tmp = Path(folder) / "scores.zip"
                with urllib.request.urlopen(f"https://codeload.github.com/{repo}/zip/{ref}", timeout=120) as res:
                    with tmp.open("wb") as out:
                        while chunk := res.read(1024 * 1024):
                            out.write(chunk)
                with zipfile.ZipFile(tmp) as z:
                    for row in catalog:
                        if row["source_dataset"] != group:
                            continue
                        src = row["source_path"]
                        if group == "ASAP":
                            if src not in sources:
                                continue
                            xml = sources[src]
                        else:
                            stem = Path(src).stem
                            src = f"midi/{stem}.mid"
                            candidates = [f for f in z.namelist() if "/scores_edited/" in f
                                          and Path(f).stem.lower() == stem.lower()
                                          and f.lower().endswith((".xml", ".musicxml"))]
                            if len(candidates) != 1:
                                rejected += 1
                                continue
                            xml = candidates[0].split("/", 1)[1]
                        try:
                            entries[row["midi_file"]] = pair(z, src, xml, row, repo, z.comment.decode() or ref)
                        except (ET.ParseError, KeyError, ValueError, FileExistsError) as exc:
                            print("Unmatched", src, type(exc).__name__)
                            rejected += 1
        except (OSError, zipfile.BadZipFile) as exc:
            print(group, type(exc).__name__, getattr(exc, "code", ""))
            rejected += 1
    tmp = SHEETS.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=next(iter(entries.values())).keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(entries.values())
    tmp.replace(SHEETS)
    return rejected


def pending(catalog, log):
    if log["bucket"] != BUCKET or log.get("s3_prefix"):
        raise ValueError("Unexpected S3 destination")
    seen = {item["sha256"] for item in log["successful_uploads"]}
    for sheet in rows(SHEETS):
        if sheet["status"] != "paired":
            continue
        midi = local(sheet["midi_file"])
        if midi.with_suffix(".musicxml") != local(sheet["sheet_file"]) or digest(midi.read_bytes()) != sheet["midi_sha256"]:
            raise ValueError(midi)
        if sheet["sheet_sha256"] not in seen:
            seen.add(sheet["sheet_sha256"])
            yield dict(sheet, midi_file=sheet["sheet_file"], sha256=sheet["sheet_sha256"])
    for row in catalog:
        if row["sha256"] not in seen:
            seen.add(row["sha256"])
            yield row


def upload(client, row):
    path = local(row["midi_file"])
    body = path.read_bytes()
    key = path.relative_to(CUSTOM).as_posix()
    if digest(body) != row["sha256"] or path.suffix not in (".musicxml", ".midi"):
        raise ValueError(path)
    content_type = "audio/midi" if path.suffix == ".midi" else "application/vnd.recordare.musicxml+xml"
    result = dict(local_path=row["midi_file"], s3_key=key, sha256=row["sha256"],
                  size_bytes=len(body), content_type=content_type, source_dataset=row["source_dataset"],
                  source_url=row["source_url"], license=row["license"])
    try:
        response = client.put_object(Bucket=BUCKET, Key=key, Body=body, IfNoneMatch="*",
                                     ContentType=content_type, Metadata={"sha256": row["sha256"]})
        if response["ResponseMetadata"]["HTTPStatusCode"] != 200:
            raise OSError("Upload unconfirmed")
    except Exception as exc:
        code = getattr(exc, "response", {}).get("Error", {}).get("Code", type(exc).__name__)
        return dict(s3_key=key, error_code=code)
    return dict(result, status="uploaded", logged_at=now())


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--fetch-sheets", action="store_true")
    args.add_argument("--upload", action="store_true")
    opts = args.parse_args()
    if subprocess.check_output(["git", "branch", "--show-current"], text=True, cwd=ROOT).strip() != "agent-dev":
        raise SystemExit("Expected branch agent-dev")
    catalog = rows(CUSTOM.parent / "custom_manifest.csv")
    rejected = fetch_sheets(catalog) if opts.fetch_sheets else 0
    log = json.loads(LOG.read_text())
    todo = list(pending(catalog, log))
    print("Pending uploads", len(todo), "sheet retrieval or match errors", rejected)
    if not opts.upload or not todo:
        return int(bool(rejected))
    import boto3
    from botocore.config import Config
    client = boto3.client("s3", region_name=os.environ["piano_midi_default_region"],
                          aws_access_key_id=os.environ["piano_midi_access_key"],
                          aws_secret_access_key=os.environ["piano_midi_secret_key"],
                          config=Config(request_checksum_calculation="when_required"))
    errors = []
    sent = 0
    log["started_at"] = now()
    log["region"] = client.meta.region_name
    log["inventory_count"] = sum(p.is_file() for p in CUSTOM.rglob("*"))
    log["pending_sheet_downloads"] = sum(r["status"] == "pending" for r in rows(SHEETS))
    log["pending_sheet_uploads"] = sum(r["midi_file"].endswith(".musicxml") for r in todo)
    log["pending_midi"] = len(todo) - log["pending_sheet_uploads"]
    with ThreadPoolExecutor(8) as pool:
        for start in range(0, len(todo), 128):
            for record in pool.map(lambda r: upload(client, r), todo[start:start + 128]):
                if "error_code" in record:
                    errors.append(record)
                else:
                    log["successful_uploads"].append(record)
                    sent += 1
                    field = "pending_midi" if record["s3_key"].endswith(".midi") else "pending_sheet_uploads"
                    log[field] -= 1
            log.update(errors=errors, updated_at=now(), uploaded_this_run=sent,
                       failed_this_run=len(errors), completed_at=now() if sent == len(todo) and not log["pending_sheet_downloads"] else None)
            tmp = LOG.with_suffix(".tmp")
            tmp.write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n")
            tmp.replace(LOG)
            print("Uploaded", sent, "errors", len(errors), flush=True)
            if len(errors) >= 8:
                break
    return int(bool(errors or rejected))


if __name__ == "__main__":
    raise SystemExit(main())
