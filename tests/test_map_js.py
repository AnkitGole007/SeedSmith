import json
import shutil
import subprocess
from pathlib import Path

import pytest

from seedsmith.spec import STRUCTURES

MAP_JS = Path(__file__).resolve().parent.parent / "src" / "seedsmith" / "static" / "map" / "map.js"

# Java 11, WorldOptions.parseSeed logic (Long.parseLong of the trimmed text, else String.hashCode),
# run on 2026-12-26 with javac -encoding UTF-8
JAVA = {
    "seedsmith": "647382066",
    "Glacier": "1772835215",
    "12345": "12345",
    "-4172144997902289642": "-4172144997902289642",
    "+42": "42",
    " 7 ": "7",
    "9223372036854775808": "-1773151197",  # one past the long range, so hashCode
    "héllo ☃": "289802289",
    "Ünïcødé 🌍": "-1040240454",  # the globe is a UTF-16 surrogate pair
}

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def run_node(script: str) -> object:
    out = subprocess.run(["node", "-e", script, str(MAP_JS)], capture_output=True, text=True, check=True, encoding="utf-8")
    return json.loads(out.stdout)


def test_parse_seed_matches_java():
    script = ("const m = require(process.argv[1]); const cases = " + json.dumps(list(JAVA)) + ";"
              "console.log(JSON.stringify(cases.map(c => String(m.parseSeed(c)))));")
    assert dict(zip(JAVA, run_node(script))) == JAVA


def test_blank_seed_is_none():
    assert run_node("const m = require(process.argv[1]); console.log(JSON.stringify(m.parseSeed('  ') === null));") is True


def test_map_placements_equal_the_spec():
    got = run_node("const m = require(process.argv[1]); console.log(JSON.stringify(m.STRUCTURES));")
    for name, st in got.items():
        p = STRUCTURES[name].placement
        assert (st["spacing"], st["separation"], st["salt"], st["triangular"]) == (
            p["spacing"], p["separation"], p["salt"], p.get("spread_type") == "triangular"), name
