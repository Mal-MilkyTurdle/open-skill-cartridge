"""Offline, cards-only vendor release demo. Zero model weights or external dependencies."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from skillpm import catalog, formats
from skillpm.manager import session
from skillpm.runtime import execute

EXAMPLES = Path(__file__).resolve().parent
PIN = "d0d07a7d0db27912318bb822b75f9189dffe73af96372e79ff75a853e7e26917"


def example() -> dict:
    with TemporaryDirectory(prefix="vendor-") as tmp:
        release = Path(tmp) / "release"
        home = Path(tmp) / "customer"
        archive = release / "blender-1.0.0.cartridge.zip"
        digest = formats.build(EXAMPLES / "vendor" / "blender", archive)
        catalog.need(
            archive.read_bytes() == (EXAMPLES / "release" / archive.name).read_bytes(),
            "ZIP bytes differ from the example.",
        )
        index = catalog.build_index(release, sequence=1)
        catalog.need(index["sha256"] == PIN, "Example catalog hash mismatch")
        with session(home) as db:
            db.source("demo", release, pin=PIN)
            package = db.install("blender@1.0.0")
        with session(home) as db:
            db.verify()
            plan = db.plan("blender", model="example/base", revision=None, contract="json_array")
            m, _ = db.current("blender")
            hit = db.search("blender", "bpy.ops.export_scene.gltf", 1)["hits"]
        catalog.need(len(hit) == 1 and hit[0]["id"] == "gltf_export", "Lookup failed")

        def mock(*, prompt, cards, reflex):
            catalog.need(reflex is None, "Unexpected reflex")
            return '[["GLB",true]]' if cards else '["GLB",true]'

        trial = execute(
            m,
            prompt="Return format and selection flag.",
            cards=hit,
            generate=mock,
            model="example/base",
            revision=None,
            contract="json_array",
            recipe="sb",
        )
        catalog.need(trial["ok"] and len(trial["attempts"]) == 2, "Retry failed")
        return dict(
            status="pass",
            id=package["id"],
            version=package["version"],
            archive_sha256=digest,
            primary_mode=plan["primary_mode"],
            card_id=hit[0]["id"],
            mock_attempts=trial["attempts"],
            behavior="untested",
        )


if __name__ == "__main__":
    print(json.dumps(example(), indent=2))
