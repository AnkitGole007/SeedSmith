import hashlib
import socket

import pytest

import check


def test_parse_locate_found_tag_with_variant():
    # exact text from CI run 51986792712 (1.21.1, seed 12345)
    r = check.parse_locate("#minecraft:village", "The nearest #minecraft:village (minecraft:village_plains) "
                                                 "is at [-144, ~, -832] (835 blocks away)")
    assert (r["found"], r["variant"], r["x"], r["z"], r["distance"]) == (
        True, "minecraft:village_plains", -144, -832, 835)


def test_parse_locate_found_single_structure():
    r = check.parse_locate("minecraft:monument", "The nearest minecraft:monument is at [120, ~, 344] (366 blocks away)")
    assert (r["found"], r["variant"], r["x"]) == (True, "minecraft:monument", 120)


def test_parse_locate_unknown_output_fails():
    with pytest.raises(SystemExit, match="unrecognised"):
        check.parse_locate("#minecraft:village", "Unknown or incomplete command")


def test_parse_locate_not_found():
    r = check.parse_locate("#minecraft:village", 'Could not find a structure of type "#minecraft:village" nearby')
    assert r["found"] is False


def test_parse_enabled_packs_ignores_available_line():
    text = ("There are 2 data pack(s) enabled: [vanilla (built-in)], [file/no_villages (world)]"
            "There are 1 data pack(s) available: [file/other (world)]")
    assert check.parse_enabled_packs(text) == ["vanilla", "file/no_villages"]


def test_wrong_sha1_fails():
    data = b"jar bytes"
    assert check.verify_sha1(data, hashlib.sha1(data).hexdigest())
    with pytest.raises(SystemExit, match="SHA1 mismatch"):
        check.verify_sha1(data, "0" * 40)


def test_rcon_packet_round_trip():
    a, b = socket.socketpair()
    a.sendall(check.rcon_packet(7, 2, "locate structure #minecraft:village"))
    assert check.read_packet(b) == (7, 2, "locate structure #minecraft:village")
    a.close()
    b.close()


def test_refuses_without_eula(monkeypatch):
    monkeypatch.delenv("MINECRAFT_EULA", raising=False)
    with pytest.raises(SystemExit, match="MINECRAFT_EULA"):
        check.main(["--seed", "12345"])


@pytest.mark.parametrize("bad", ["../../src", "missing_pack"])
def test_refuses_datapack_outside_fixtures(bad):
    with pytest.raises(SystemExit, match="datapack must be"):
        check.main(["--seed", "12345", "--datapack", bad])


def test_refuses_bad_structure_id():
    with pytest.raises(SystemExit, match="structures must be"):
        check.main(["--seed", "12345", "--structures", "village; stop"])


def test_probe_points_ring():
    assert check.probe_points(0) == []
    pts = check.probe_points(1500)
    assert len(pts) == 8 and (0, 0) not in pts and (1500, -1500) in pts
