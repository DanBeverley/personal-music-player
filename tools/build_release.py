"""Build and package one committed Neatie source tree for a host rehearsal."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile


FLUTTER_VERSION = "3.44.0"
WEB_TARGET = "lib/web/web_app.dart"
WEB_DEFINES = {
    "NEATIE_DEMAND_DRIVEN": "true",
    "NEATIE_HLS_PRIMARY": "true",
    "NEATIE_SAME_ORIGIN_API": "true",
    "NEATIE_INDEXED_AUDIO_WINDOW": "true",
    "NEATIE_PLAYBACK_METRICS": "true",
    "WEB_PLAYLIST_WRITES": "true",
}
BACKEND_FILES = (
    ".dockerignore", "Dockerfile", "requirements.txt", "api_app.py", "server.py",
    "worker_main.py", "trainer_main.py", "langgraph_assistant.py",
    "catalog_acceptance_fixtures.json",
)


def run(args, *, cwd, capture=False):
    return subprocess.run(
        args, cwd=cwd, check=True, text=True,
        stdout=subprocess.PIPE if capture else None,
    ).stdout


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def write_archive(tree, path, timestamp):
    files = sorted(item for item in tree.rglob("*") if item.is_file())
    with path.open("xb") as file, gzip.GzipFile(
        fileobj=file, mode="wb", filename="", mtime=0,
    ) as compressed, tarfile.open(fileobj=compressed, mode="w|") as archive:
        for item in files:
            relative = item.relative_to(tree).as_posix()
            info = archive.gettarinfo(str(item), arcname=relative)
            info.mtime = timestamp
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mode = 0o755 if relative.endswith(".sh") else 0o644
            with item.open("rb") as data:
                archive.addfile(info, data)


def extract_commit(source, destination):
    with tarfile.open(source) as archive:
        members = archive.getmembers()
        if any(
            not (member.isfile() or member.isdir())
            or not (destination / member.name).resolve().is_relative_to(destination)
            for member in members
        ):
            raise ValueError("The Git archive contains an unsupported path or file type")
        archive.extractall(destination, members=members)


def copy_host_payload(source, destination, bundle):
    backend = Path("ingestion/python_proxy")
    (destination / backend).mkdir(parents=True)
    for name in BACKEND_FILES:
        shutil.copyfile(source / backend / name, destination / backend / name)
    shutil.copytree(source / backend / "auralis_backend", destination / backend / "auralis_backend")
    deployment = destination / "deploy/production"
    shutil.copytree(source / "deploy/production", deployment)
    for script in deployment.glob("*.sh"):
        script.write_bytes(script.read_bytes().replace(b"\r\n", b"\n"))
    shutil.copytree(bundle, destination / "app/build/web")


def write_checksum(path):
    receipt = path.with_suffix(path.suffix + ".sha256")
    with receipt.open("x", encoding="utf-8") as file:
        file.write(f"{digest(path)}  {path.name}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD", help="Git commit to export")
    parser.add_argument("--output", type=Path, required=True, help="New release .tar.gz")
    parser.add_argument("--source-output", type=Path, help="Separate reproducible Git source .tar.gz")
    parser.add_argument("--flutter", default=shutil.which("flutter"))
    parser.add_argument("--offline", action="store_true", help="Use cached Flutter packages")
    parser.add_argument("--public-web-config", type=Path,
                        help="JSON with public Supabase URL and anon key")
    args = parser.parse_args()
    if not args.flutter:
        parser.error("Flutter is required")
    output = args.output.resolve()
    if not output.name.endswith(".tar.gz"):
        parser.error("--output must end in .tar.gz")
    source_output = (args.source_output or output.with_name(
        output.name.removesuffix(".tar.gz") + "-source.tar.gz")).resolve()
    if source_output == output or not source_output.name.endswith(".tar.gz"):
        parser.error("Choose a separate .tar.gz filename for the source archive")
    for path in (output, source_output):
        if path.exists() or path.with_suffix(path.suffix + ".sha256").exists():
            parser.error("Choose new output filenames")
        path.parent.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[1]
    commit = run(["git", "rev-parse", "--verify", args.ref + "^{commit}"],
                 cwd=root, capture=True).strip()
    timestamp = int(run(["git", "show", "-s", "--format=%ct", commit],
                        cwd=root, capture=True))
    flutter = [args.flutter, "--no-version-check"]
    version = json.loads(run([*flutter, "--version", "--machine"], cwd=root, capture=True))
    if version["frameworkVersion"] != FLUTTER_VERSION:
        parser.error(f"Use Flutter {FLUTTER_VERSION}, matching CI")
    public = (json.loads(args.public_web_config.read_text(encoding="utf-8"))
              if args.public_web_config else {})
    if not isinstance(public, dict) or (public and set(public) != {"SUPABASE_URL", "SUPABASE_ANON_KEY"}):
        parser.error("Supply both public Supabase settings or omit the config for guest-only testing")
    if public and not all(isinstance(value, str) and value.strip() for value in public.values()):
        parser.error("Public Supabase settings must be nonempty strings")

    with tempfile.TemporaryDirectory(prefix="neatie-build-", dir=output.parent) as temporary:
        staging = Path(temporary)
        exported = staging / "source"
        exported.mkdir()
        source = staging / "commit.tar"
        run(["git", "archive", "--format=tar", "--output", str(source), commit], cwd=root)
        extract_commit(source, exported)
        app = exported / "app"
        get = [*flutter, "pub", "get", "--enforce-lockfile"]
        run([*get, "--offline"] if args.offline else get, cwd=app)
        config = staging / "defines.json"
        config.write_text(json.dumps({**WEB_DEFINES, **public}), encoding="utf-8")
        run([*flutter, "build", "web", "--release", "--no-pub", "--no-web-resources-cdn",
             "--target", WEB_TARGET, "--dart-define-from-file", str(config)], cwd=app)

        manifest = {
            "source_commit": commit,
            "source_sha256": digest(source),
            "flutter": {field: version[field] for field in (
                "frameworkVersion", "frameworkRevision", "engineRevision", "dartSdkVersion",
            )},
            "web_target": WEB_TARGET,
            "web_defines": WEB_DEFINES,
            "public_web_config_sha256": digest(config),
            "web_auth_configured": bool(public),
            "hashes": {},
        }
        manifest["source_inputs"] = {"app/pubspec.lock": digest(app / "pubspec.lock")}
        bundle = app / "build/web"
        assert (bundle / "index.html").stat().st_size and (bundle / "main.dart.js").stat().st_size
        for symbols in (bundle / "canvaskit").rglob("*.symbols"):
            symbols.unlink()
        payload = staging / "package"
        copy_host_payload(exported, payload, bundle)
        manifest["hashes"] = {
            item.relative_to(payload).as_posix(): digest(item)
            for item in sorted(payload.rglob("*")) if item.is_file()
        }
        with tempfile.TemporaryDirectory(prefix="neatie-source-", dir=source_output.parent) as source_temp:
            packed_source = Path(source_temp) / "source.tar.gz"
            with source.open("rb") as git_tar, packed_source.open("xb") as raw:
                with gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=0) as compressed:
                    shutil.copyfileobj(git_tar, compressed)
            manifest["source_archive_sha256"] = digest(packed_source)
            (payload / "release-manifest.json").write_text(
                json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            packed = staging / "release.tar.gz"
            write_archive(payload, packed, timestamp)
            os.link(packed_source, source_output)
            try:
                os.link(packed, output)
            except OSError:
                source_output.unlink()
                raise
    for path in (output, source_output):
        write_checksum(path)
        print(path)


if __name__ == "__main__":
    main()
