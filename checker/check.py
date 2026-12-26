"""Server check: run a vanilla Java 1.21.1 server with a seed and an optional datapack,
then report /datapack list and /locate results as JSON.
With --biome it also runs /locate biome from world spawn and reads world spawn from level.dat.

    python checker/check.py --seed 12345 --datapack fixtures/datapacks/no_villages \
        --structures "#minecraft:village" --out report.json

The server jar comes from Mojang's version manifest at run time and is checked against the
manifest's SHA1. It is never stored in the repo. The server needs MINECRAFT_EULA=true in the
environment, because starting it accepts the Minecraft EULA (https://aka.ms/MinecraftEULA).
Stdlib only, so the CI job needs no pip install.
"""
import argparse
import gzip
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import struct
import subprocess  # runs the Java server with fixed arguments  # nosec B404
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

VERSION = "1.21.1"
MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
RCON_PORT = 25575
READY_TIMEOUT_S = 600
LOCATE_TIMEOUT_S = 300


def fetch(url: str) -> bytes:
    if not url.startswith("https://"):
        raise ValueError(f"refusing non-https URL: {url}")
    with urllib.request.urlopen(url, timeout=120) as r:  # https only, checked above  # nosec B310
        data: bytes = r.read()
    return data


def server_download(version: str = VERSION) -> Dict[str, Any]:
    """Return Mojang's {url, sha1, size} for the version's server jar."""
    manifest = json.loads(fetch(MANIFEST_URL))
    entry = next(v for v in manifest["versions"] if v["id"] == version)
    info: Dict[str, Any] = json.loads(fetch(entry["url"]))["downloads"]["server"]
    return info


def verify_sha1(data: bytes, expected: str) -> str:
    actual = hashlib.sha1(data, usedforsecurity=False).hexdigest()  # Mojang publishes SHA1
    if actual != expected:
        raise SystemExit(f"server jar SHA1 mismatch: expected {expected}, got {actual}")
    return actual


# --- RCON (https://minecraft.wiki/w/RCON): little-endian int32 length, id, type, body, two NUL bytes
def rcon_packet(req_id: int, kind: int, body: str) -> bytes:
    payload = struct.pack("<ii", req_id, kind) + body.encode("utf-8") + b"\x00\x00"
    return struct.pack("<i", len(payload)) + payload


def read_packet(sock: socket.socket) -> tuple[int, int, str]:
    def read_exact(n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("RCON connection closed")
            buf += chunk
        return buf

    (length,) = struct.unpack("<i", read_exact(4))
    data = read_exact(length)
    req_id, kind = struct.unpack("<ii", data[:8])
    return req_id, kind, data[8:-2].decode("utf-8")


class Rcon:
    def __init__(self, password: str, port: int = RCON_PORT) -> None:
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=LOCATE_TIMEOUT_S)
        self.sock.sendall(rcon_packet(1, 3, password))
        req_id, _, _ = read_packet(self.sock)
        if req_id == -1:
            raise ConnectionError("RCON login refused")

    def command(self, cmd: str) -> str:
        # ponytail: one response packet per command; outputs over 4096 bytes would be cut, ours are short
        self.sock.sendall(rcon_packet(2, 2, cmd))
        return read_packet(self.sock)[2]

    def close(self) -> None:
        self.sock.close()


# 1.21.1 output, seen in CI run 51986792712 and the local biome spike (PROGRESS.md 2026-12-26):
#   The nearest #minecraft:village (minecraft:village_plains) is at [-144, ~, -832] (835 blocks away)
#   The nearest minecraft:cherry_grove is at [-416, 144, 768] (949 blocks away)
#   Could not find a structure of type "#minecraft:village" nearby
# The biome "not found" text is not yet seen in a run; the regex takes only its stable start.
LOCATE_FOUND = re.compile(
    r"The nearest (\S+)(?: \((\S+)\))? is at \[(-?\d+), (~|-?\d+), (-?\d+)\] \((\d+) blocks away\)")
LOCATE_NONE = re.compile(r"Could not find a (?:structure|biome) of type \"[^\"]+\"")


def parse_locate(structure: str, text: str) -> Dict[str, Any]:
    """Unknown output raises, so a changed message format fails the run instead of reading as 'none found'"""
    m = LOCATE_FOUND.search(text)
    if m:
        return {"structure": structure, "found": True, "variant": m.group(2) or m.group(1),
                "x": int(m.group(3)), "y": None if m.group(4) == "~" else int(m.group(4)),
                "z": int(m.group(5)), "distance": int(m.group(6)), "raw": text}
    if LOCATE_NONE.search(text):
        return {"structure": structure, "found": False, "raw": text}
    raise SystemExit(f"unrecognised /locate output: {text!r}")


def parse_enabled_packs(text: str) -> List[str]:
    """'There are 2 data pack(s) enabled: [vanilla (built-in)], [file/x (world)]' -> ['vanilla', 'file/x']"""
    if "enabled:" not in text:
        return []
    enabled = text.split("enabled:", 1)[1].split("There ", 1)[0]  # RCON joins the "available" line on
    return re.findall(r"\[([^\]\s]+)(?: \([^)]*\))?\]", enabled)


def write_server_dir(root: Path, seed: str, password: str, datapack: Optional[Path]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "eula.txt").write_text("eula=true\n")  # only reached when MINECRAFT_EULA=true, see main()
    (root / "server.properties").write_text("\n".join([
        f"level-seed={seed}",
        "enable-rcon=true",
        f"rcon.port={RCON_PORT}",
        f"rcon.password={password}",
        "server-ip=127.0.0.1",
        "spawn-protection=0",
        "max-players=1",
        "view-distance=2",
        "simulation-distance=2",
    ]) + "\n")
    if datapack:
        packs = root / "world" / "datapacks"
        packs.mkdir(parents=True, exist_ok=True)
        if datapack.is_dir():
            shutil.copytree(datapack, packs / datapack.name)
        else:
            shutil.copyfile(datapack, packs / datapack.name)


def level_spawn(world: Path) -> List[int]:
    """SpawnX, SpawnY, SpawnZ from level.dat (gzip NBT). Ponytail: finds the three int tags by name
    instead of parsing NBT; a real parser if more fields are ever needed."""
    raw = gzip.decompress((world / "level.dat").read_bytes())
    out = []
    for name in (b"SpawnX", b"SpawnY", b"SpawnZ"):
        i = raw.index(b"\x03" + struct.pack(">H", len(name)) + name) + 3 + len(name)
        out.append(struct.unpack(">i", raw[i:i + 4])[0])
    return out


def wait_ready(log: Path, proc: "subprocess.Popen[bytes]") -> float:
    start = time.monotonic()
    while time.monotonic() - start < READY_TIMEOUT_S:
        if proc.poll() is not None:
            raise SystemExit(f"server exited early with code {proc.returncode}:\n{log.read_text()[-3000:]}")
        if "RCON running on" in log.read_text(errors="replace"):
            return round(time.monotonic() - start, 1)
        time.sleep(2)
    raise SystemExit(f"server not ready after {READY_TIMEOUT_S} s")


def probe_points(distance: int) -> List[tuple[int, int]]:
    """8 points on a square ring around x 0, z 0; none when distance is 0"""
    if distance <= 0:
        return []
    d = distance
    return [(x, z) for x in (-d, 0, d) for z in (-d, 0, d) if (x, z) != (0, 0)]


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--seed", required=True)
    p.add_argument("--datapack", default="", help="repo path to a pack folder or .zip, or empty for vanilla")
    p.add_argument("--structures", default="#minecraft:village", help="comma-separated /locate targets")
    p.add_argument("--workdir", default="server")
    p.add_argument("--out", default="report.json")
    p.add_argument("--probe-distance", type=int, default=0,
                   help="also /locate from 8 points this many blocks from x 0, z 0, for the preview plot")
    p.add_argument("--biome", default="", help="also /locate biome from world spawn, for example minecraft:cherry_grove")
    p.add_argument("--break-sha1", action="store_true", help="test only: expect a wrong hash, the run must fail")
    args = p.parse_args(argv)

    if not re.fullmatch(r"-?\d{1,19}", args.seed):
        raise SystemExit("seed must be an integer")
    structures = [s.strip() for s in args.structures.split(",") if s.strip()]
    resource = r"#?[a-z0-9_.-]+:[a-z0-9_./-]+"
    if not (structures or args.biome) or not all(re.fullmatch(resource, s) for s in structures):
        raise SystemExit("structures must be resource ids like minecraft:monument or #minecraft:village")
    if args.biome and not re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+", args.biome):
        raise SystemExit("biome must be a resource id like minecraft:cherry_grove")
    datapack = None
    if args.datapack:
        repo = Path(__file__).resolve().parent.parent
        datapack = (repo / args.datapack).resolve()
        ok_dir = datapack.is_dir() and (datapack / "pack.mcmeta").is_file()
        ok_zip = datapack.is_file() and datapack.suffix == ".zip"
        if repo not in datapack.parents or not (ok_dir or ok_zip):
            raise SystemExit(f"datapack must be a folder with pack.mcmeta, or a .zip, inside {repo}")
    if os.environ.get("MINECRAFT_EULA") != "true":
        raise SystemExit("set MINECRAFT_EULA=true to accept the Minecraft EULA before the server starts")

    total_start = time.monotonic()
    info = server_download()
    expected = "0" * 40 if args.break_sha1 else info["sha1"]
    jar = fetch(info["url"])
    sha1 = verify_sha1(jar, expected)
    root = Path(args.workdir)
    password = secrets.token_urlsafe(16)
    write_server_dir(root, args.seed, password, datapack)
    (root / "server.jar").write_bytes(jar)

    log_path = root / "server.log"
    with open(log_path, "wb") as log:
        proc = subprocess.Popen(["java", "-Xmx2G", "-jar", "server.jar", "nogui"],  # fixed args  # nosec B603 B607
                                cwd=root, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        try:
            ready_s = wait_ready(log_path, proc)
            rcon = Rcon(password)
            packs_raw = rcon.command("datapack list")
            results = []
            for s in structures:
                t = time.monotonic()
                # from x 0, z 0, not world spawn, so distances match clear_radius in seedsmith.verify
                r = parse_locate(s, rcon.command(f"execute positioned 0 0 0 run locate structure {s}"))
                r["seconds"] = round(time.monotonic() - t, 1)
                results.append(r)
            biome = None
            if args.biome:
                # RCON commands run from world spawn (local spike: 949 blocks from spawn, 873 from x 0, z 0)
                biome = parse_locate(args.biome, rcon.command(f"locate biome {args.biome}"))
            probes = []
            for px, pz in probe_points(args.probe_distance):
                for s in structures:
                    r = parse_locate(s, rcon.command(f"execute positioned {px} 0 {pz} run locate structure {s}"))
                    probes.append({**r, "from": [px, pz]})
            rcon.command("stop")
            rcon.close()
            proc.wait(timeout=120)
        finally:
            if proc.poll() is None:
                proc.kill()

    spawn = level_spawn(root / "world")  # written when the server stops
    report = {
        "version": VERSION, "seed": args.seed, "server_jar_sha1": sha1,
        "datapack": datapack.name if datapack else None,
        "datapacks_enabled": parse_enabled_packs(packs_raw), "datapack_list_raw": packs_raw,
        "results": results, "probes": probes, "spawn": spawn, "biome": biome, "server_ready_s": ready_s,
        "total_s": round(time.monotonic() - total_start, 1),
    }
    Path(args.out).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    if datapack and f"file/{datapack.name}" not in report["datapacks_enabled"]:
        print(f"datapack file/{datapack.name} is not enabled", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
