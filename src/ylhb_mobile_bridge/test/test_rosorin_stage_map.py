import hashlib
import io
import json
from pathlib import Path
import struct
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))
from rosorin_stage_map import stage_map


def test_stage_map_preserves_last_selection_on_corrupt_download(tmp_path, monkeypatch):
    token = tmp_path / "device"
    token.write_text("test-device-key")
    monkeypatch.setenv("ROSORIN_DEVICE_TOKEN_FILE", str(token))
    monkeypatch.setenv("YLHB_CLOUD_BASE_URL", "https://device.test")
    monkeypatch.delenv("YLHB_CLOUD_CA_FILE", raising=False)
    pgm = b"P5\n2 2\n255\n" + bytes([0, 254, 205, 0])
    yaml = b"image: room.pgm\nresolution: 0.05\norigin: [1, 2, 0]\nfree_thresh: 0.196\noccupied_thresh: 0.65\n"
    manifest = dict(id="map_room", siteId="site", filesReady=True, status="AVAILABLE",
                    width=2, height=2, pgmName="room.pgm", yamlName="room.yaml",
                    pgmSha256=hashlib.sha256(pgm).hexdigest(), yamlSha256=hashlib.sha256(yaml).hexdigest())
    parts = dict(manifest=json.dumps(manifest).encode(), yaml=yaml, pgm=pgm)

    def fetch(request, **kwargs):
        assert request.get_header("Authorization") == "Bearer test-device-key"
        return io.BytesIO(parts[request.full_url.split("/")[-1]])

    monkeypatch.setattr("rosorin_stage_map.urllib.request.urlopen", fetch)
    root = tmp_path / "navigation"
    selected = stage_map(root, "map_room")
    grid = struct.pack("<IIfddd", 2, 2, .05, 1, 2, 0) + bytes([255, 100, 100, 0])
    assert selected["gridSha256"] == hashlib.sha256(grid).hexdigest()
    parts["pgm"] += b"changed"
    with pytest.raises(ValueError, match="MAP_FILE_MISMATCH"):
        stage_map(root, "map_room")
    assert json.loads((root / "selected.json").read_bytes()) == selected
    assert (root / "map_room/room.pgm").read_bytes() == pgm
