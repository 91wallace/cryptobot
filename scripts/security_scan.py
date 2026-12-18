"""Offline Git security checks. Reports locations and categories, never values.

Default: tracked working files. --staged: exact index blobs. --history: all
reachable historical blobs (including tags/remotes), without rewriting history.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


RULES = {
    "private-key": re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY-----"),
    "provider-token": re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|AKIA[A-Z0-9]{16}|xox[baprs]-[A-Za-z0-9-]{20,})\b"),
    "telegram-token": re.compile(rb"\b[0-9]{8,12}:[A-Za-z0-9_-]{35}\b"),
    "credential-url": re.compile(rb"(?<![a-zA-Z0-9+.-])[a-zA-Z][a-zA-Z0-9+.-]*://[^\s/:]+:[^\s/@]+@"),
    "google-api-key": re.compile(rb"\bAIza[0-9A-Za-z_-]{35}\b"),
    "jwt-token": re.compile(rb"\beyJ[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\.[A-Za-z0-9_-]{12,}\b"),
    "personal-home": re.compile(rb"(?:[A-Za-z]:[/\\]+Users[/\\]+|/ho" + rb"me/|/Us" + rb"ers/)(?!opc(?:[/\\]|\b)|USER(?:[/\\]|\b)|user(?:[/\\]|\b)|runner(?:[/\\]|\b))[^\s/\\\"'<>]+", re.I),
    "deployment-ip": re.compile(rb"\b" + b"163" + rb"\.176\.209\.126\b"),
}
ASSIGNMENT = re.compile(rb'''(?i)["']?\b(?:[a-z0-9_]{1,64}_)?(?:api_key|api_secret|api_passphrase|password|passwd|access_token|auth_token|secret_key|private_key)["']?\s*[:=]\s*["']([^"'\r\n]+)["']''')
PLACEHOLDER = re.compile(rb"(?i)^(?:test(?:[-_].*)?|dummy(?:[-_].*)?|example(?:[-_].*)?|placeholder|changeme|change_me|your[-_].*|xxx+|\*+|<[^>]+>)$")
ENV_ASSIGNMENT = re.compile(rb'''(?i)^\s*(?:export\s+)?[A-Z0-9_]*(?:API_KEY|API_SECRET|API_PASSPHRASE|PASSWORD|ACCESS_TOKEN|AUTH_TOKEN|SECRET_KEY)\s*=\s*([^\s#"']{8,})\s*(?:#.*)?$''')
PREFILTERS = {
    "private-key": (b"PRIVATE KEY-----",),
    "provider-token": (b"gh", b"AKIA", b"xox"),
    "telegram-token": (b":",),
    "credential-url": (b"://",),
    "google-api-key": (b"AIza",),
    "jwt-token": (b"eyJ",),
    "personal-home": (b"users", b"/ho" + b"me/"),
    "deployment-ip": (b"163.",),
}


def findings(data):
    result = []
    for number, line in enumerate(data.splitlines(), 1):
        lower = line.lower()
        for label, pattern in RULES.items():
            candidate = lower if label == "personal-home" else line
            if not any(marker in candidate for marker in PREFILTERS[label]):
                continue
            if pattern.search(line):
                result.append((number, label))
        if not any(marker in lower for marker in (b"key", b"secret", b"password", b"passwd", b"token", b"passphrase")):
            continue
        for match in ASSIGNMENT.finditer(line):
            value = match.group(1)
            if len(value) >= 8 and not PLACEHOLDER.fullmatch(value) and not any(x in value for x in (b"${", b"os.environ", b"os.getenv", b"getenv(", b"self.", b"config.", b" ", b"\\", b"(", b"{", b"[")):
                result.append((number, "literal-credential-review"))
        env_match = ENV_ASSIGNMENT.fullmatch(line)
        if env_match:
            value = env_match.group(1)
            if not PLACEHOLDER.fullmatch(value) and not any(x in value for x in (b"${", b"(", b"{", b"[")):
                result.append((number, "dotenv-credential-review"))
    return result


def forbidden(path):
    p = path.lower().replace("\\", "/")
    name = p.rsplit("/", 1)[-1]
    return ((name.startswith(".env") and name != ".env.example")
            or name in ("id_rsa", "id_ed25519", "credentials.json", "secrets.json", "secrets.toml", "config.local.json", ".netrc", ".npmrc", ".pypirc")
            or p.endswith((".pem", ".key", ".p12", ".pfx", ".sqlite", ".sqlite3", ".db", ".parquet", ".feather", ".bundle"))
            or ("/" + p).startswith("/output/trades_")
            or any(part in p.split("/") for part in ("datasets", "market_data", "candles", "ticks")))


def index_blobs():
    proc = subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        for entry in git("ls-files", "--stage", "-z").split(b"\0"):
            if not entry:
                continue
            metadata, raw = entry.split(b"\t", 1)
            mode, oid, stage = metadata.split()
            if stage != b"0" or mode == b"160000":
                raise RuntimeError("Unmerged index or unsupported submodule")
            proc.stdin.write(oid + b"\n")
            proc.stdin.flush()
            header = proc.stdout.readline().split()
            data = proc.stdout.read(int(header[2]))
            proc.stdout.read(1)
            yield os.fsdecode(raw), data
    finally:
        proc.stdin.close()
        proc.stdout.close()
        proc.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--staged", action="store_true")
    group.add_argument("--history", action="store_true")
    args = parser.parse_args()
    os.chdir(ROOT)
    count = 0
    checked = 0
    if args.history:
        historical_paths = {os.fsdecode(raw).strip("\n") for raw in git("log", "--all", "--format=", "--name-only", "-z").split(b"\0") if raw}
        for path in sorted(historical_paths):
            if forbidden(path) or path.startswith(".agents/teamwork/"):
                print("{}: forbidden-historical-artifact".format(path))
                count += 1
        metadata = git("log", "--all", "--format=%B%x00%an%x00%ae%x00%cn%x00%ce%x00")
        for line, label in findings(metadata):
            print("commit-metadata:{} {}".format(line, label))
            count += 1
        objects = git("rev-list", "--objects", "--all").splitlines()
        proc = subprocess.Popen(["git", "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            for item in objects:
                oid = item.split(b" ", 1)[0]
                proc.stdin.write(oid + b"\n")
                proc.stdin.flush()
                header = proc.stdout.readline().split()
                size = int(header[2])
                data = proc.stdout.read(size)
                proc.stdout.read(1)
                if header[1] != b"blob":
                    continue
                checked += 1
                for line, label in findings(data):
                    print("{}:{} {}".format(oid.decode(), line, label))
                    count += 1
        finally:
            proc.stdin.close()
            proc.stdout.close()
            proc.wait()
    else:
        if args.staged:
            entries = index_blobs()
        else:
            paths = (os.fsdecode(raw) for raw in git("ls-files", "-z").split(b"\0") if raw)
            entries = ((path, (ROOT / path).read_bytes()) for path in paths if (ROOT / path).is_file())
        for path, data in entries:
            checked += 1
            if forbidden(path):
                print("{}: forbidden-artifact".format(path))
                count += 1
            for line, label in findings(data):
                print("{}:{} {}".format(path, line, label))
                count += 1
    print("Checked {}; findings {}".format(checked, count))
    return 1 if count else 0


if __name__ == "__main__":
    sys.exit(main())
