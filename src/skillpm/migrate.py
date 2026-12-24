"""Explicit vendor reissue from 0.1. No execution or model probing."""
from pathlib import Path
import shutil
import tempfile

from . import catalog, formats
from .catalog import need


def migrate(src, out, *, publisher, name, version, reflex=None, model=None,
            revision=None, contract=None):
    src, out = Path(src), Path(out)
    formats.slug(publisher)
    formats.slug(name)
    formats.version(version)
    need(not out.resolve().is_relative_to(src.resolve()), "Write outside the original release")
    with catalog.unpacked(src) as (old, root), tempfile.TemporaryDirectory() as td:
        need(old["spec_version"]=="0.1","Migration requires a 0.1 cartridge")
        src_hash = formats.sha(root/"manifest.json")
        spec = dict(spec_version="0.2", publisher=publisher, name=name, version=version,
                    domain=old["domain"], sdk_target=old["sdk_target"], license=old.get("license"),
                    x_origin_manifest_sha256=src_hash, router_prototypes=old.get("router_prototypes",[]))
        temp = Path(td)
        (temp/"cards").mkdir()
        keep = ("id","kind","title","content","domain","symbols","tags","source_file","line_start","line_end")
        with (root/formats.CARDS).open("rb") as inp, (temp/formats.CARDS).open("xb") as dst:
            for line in inp:
                if line.strip():
                    row = catalog.decode(line)
                    dst.write(catalog.encoded({k:row[k] for k in keep if k in row}))
        if reflex is not None:
            entries = [r for r in old.get("reflex_entries",[]) if r["name"]==reflex]
            need(len(entries)==1, "Select one exact legacy reflex name")
            r = entries[0]
            need(model==r["base_model_id"] and revision and contract in formats.CONTRACTS
                 and contract!="any", "Supply matching --model, immutable --revision and specific --contract")
            need(r.get("base_revision") in (None, revision)
                 and r.get("output_contract","any") in ("any",contract),
                 "Existing compatibility declaration conflicts")
            keys = ("name","path","base_model_id","format","rank","gain_mode","default_lora_scale")
            entry = {k:r[k] for k in keys}
            entry.update(base_revision=revision, output_contract=contract)
            spec["reflex_entries"] = [entry]
            (temp/"reflex").mkdir()
            shutil.copyfile(root/r["path"],temp/r["path"])
        else:
            need(model is revision is contract is None,"Use --reflex NAME to include one adapter")
        (temp/"cartridge.json").write_bytes(catalog.encoded(spec))
        sha = formats.build(temp, out)
        return dict(path=str(out),sha256=sha,origin_manifest_sha256=src_hash,
                    cards=old["cards_count"],reflex=reflex,behavior="untested")
