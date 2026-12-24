"""Local Open Skill Cartridge CLI. All machine-readable results are JSON."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

from . import __version__, catalog, compiler, formats, runtime, signing
from .manager import session


def parser():
    p = argparse.ArgumentParser(prog="skillpm", description="Open Skill Cartridge · local package manager")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--home", type=Path, default=os.environ.get("SKILL_HOME") or Path.home()/".osc-skills",
                   help="private store directory (default SKILL_HOME or ~/.osc-skills)")
    p.add_argument("--json",action="store_true",help="compact results for a host")
    subs = p.add_subparsers(dest="command",required=True)

    def cmd(name, desc):
        return subs.add_parser(name, help=desc, description=desc)

    q = cmd("init", "Scaffold a clean OSC v0.2 cartridge source directory")
    q.add_argument("out", type=Path, help="new empty output directory")
    q.add_argument("--publisher", required=True)
    q.add_argument("--name", required=True)
    q.add_argument("--release", default="1.0.0", help="semantic version X.Y.Z")
    q.add_argument("--sdk-target")
    q.add_argument("--domain")
    q.add_argument("--license", dest="license_name", default="Apache-2.0")

    q = cmd("compile", "Auto-compile Python/C#/Markdown repo or SDK into OSC v0.2 memory cards")
    q.add_argument("src", type=Path, help="source repository or SDK directory")
    q.add_argument("--out", type=Path, required=True, help="new empty OSC source directory")
    q.add_argument("--publisher", required=True)
    q.add_argument("--name", required=True)
    q.add_argument("--release", default="1.0.0")
    q.add_argument("--sdk-target")
    q.add_argument("--domain")
    q.add_argument("--license", dest="license_name", default="Apache-2.0")
    q.add_argument("--include-tests", action="store_true")
    q.add_argument("--build-zip", type=Path, help="also build deterministic .cartridge.zip archive")

    for name, desc in [("build","Compile a 0.2 vendor source into a new ZIP"),
                       ("pack","Package a verified 0.1 or 0.2 release directory")]:
        q = cmd(name,desc)
        q.add_argument("src",type=Path)
        q.add_argument("--out",type=Path,required=True)
    q = cmd("migrate","Reissue a 0.1 cartridge as 0.2, cards only unless explicitly pinned")
    q.add_argument("src",type=Path)
    q.add_argument("--out",type=Path,required=True)
    for flag in ("publisher","name","release"):
        q.add_argument("--"+flag,required=True)
    q.add_argument("--reflex",help="select a single entry by name")
    q.add_argument("--model")
    q.add_argument("--revision")
    q.add_argument("--contract",choices=formats.CONTRACTS)
    cmd("validate","Verify a release directory or ZIP without installing").add_argument("src",type=Path)
    q = cmd("index","Create a local publisher index.json from *.cartridge.zip")
    q.add_argument("directory",type=Path)
    q.add_argument("--sequence",type=int,required=True)
    q = cmd("keygen","Generate a new optional Ed25519 publisher key pair")
    q.add_argument("--private",type=Path,required=True)
    q.add_argument("--public",type=Path,required=True)
    cmd("fingerprint","Read a public key fingerprint").add_argument("public",type=Path)
    q = cmd("sign","Sign an index with the publisher's private key")
    q.add_argument("index",type=Path)
    q.add_argument("--private",type=Path,required=True)
    q.add_argument("--out",type=Path,required=True)
    sources = cmd("source","Manage approved local catalogs").add_subparsers(dest="action",required=True)
    sources.add_parser("list",help="List publisher pins and approved snapshots")
    q = sources.add_parser("add",help="Approve a named publisher and local directory or static HTTPS feed URL")
    q.add_argument("publisher")
    q.add_argument("directory",type=str,help="local directory path or https:// feed base URL")
    q.add_argument("--sha256",help="independently approved index digest")
    q.add_argument("--public",type=Path)
    q.add_argument("--fingerprint",help="independently approved key fingerprint")
    q = sources.add_parser("refresh",help="Approve a newer sequence for the same publisher")
    q.add_argument("publisher")
    q.add_argument("--from",type=str,dest="directory",help="fresh local directory or https:// feed base URL")
    q.add_argument("--sha256",help="required for a digest-pinned source")
    cmd("available","List releases in approved catalogs")
    q = cmd("install","Activate [publisher/]name[@X.Y.Z] or import an explicitly named local release")
    q.add_argument("name",nargs="?")
    q.add_argument("--file",type=Path,help="directory or ZIP, outside managed namespaces")
    q.add_argument("--sha256",help="ZIP pin, or manifest pin for a directory")
    q = cmd("update","Activate newer approved releases together")
    q.add_argument("name",nargs="?")
    q.add_argument("--dry-run",action="store_true")
    for name, desc in [("rollback","Return to the preceding activation or specify a lower @X.Y.Z"),
                       ("show","Inspect one active manifest and its provenance"),
                       ("uninstall","Deactivate by name and retain cached releases")]:
        cmd(name,desc).add_argument("name")
    for name, desc in [("list","List active or retained releases"),("verify","Recheck installed bytes and identity")]:
        q = cmd(name,desc)
        q.add_argument("--cached",action="store_true",help="include inactive retained releases")
        if name=="verify":
            q.add_argument("name",nargs="?")
            q.add_argument("--all",action="store_true")
    q = cmd("search","Rank local cards for a query")
    q.add_argument("name")
    q.add_argument("query")
    q.add_argument("--limit",type=int,default=5)
    q = cmd("plan","Resolve a verified, request-specific plan without loading a model")
    q.add_argument("name")
    q.add_argument("--model",default="")
    q.add_argument("--revision")
    q.add_argument("--contract","--output-contract",choices=formats.CONTRACTS,default="any")
    q.add_argument("--allow-reflex",action="store_true",help="opt in to one exact model, revision and contract")
    q = cmd("check-output","Check one complete response from stdin")
    q.add_argument("--contract","--output-contract",choices=formats.CONTRACTS,required=True)
    q.add_argument("--recipe",help="json_array type string, e.g. bbb or si")
    cmd("lock","Export exact active versions and manifest pins").add_argument("--out",type=Path,required=True)
    cmd("restore","Reactivate retained releases listed in a local lock").add_argument("file",type=Path)
    cmd("mcp","Run read-only stdio MCP server exposing installed verified skill cards")
    probes = cmd("probe","Run an isolated active software probe to generate a certified OSC v0.2 cartridge").add_subparsers(dest="probe_target",required=True)
    pb = probes.add_parser("blender-barriers",help="Probe local Blender 4.x tris_convert_to_quads barrier semantics")
    pb.add_argument("--blender",required=True,help="path to trusted local blender executable")
    pb.add_argument("--out",type=Path,required=True,help="output directory for certified archive & receipt")
    pb.add_argument("--publisher",default="local")
    pb.add_argument("--release",default="1.0.0")
    ps = probes.add_parser("sensor-discovery",help="Detect unexplained Blender 4.5+ controls, invent a new RNA sensor, and certify all 4,096 states")
    ps.add_argument("--blender",required=True,help="path to trusted local blender executable")
    ps.add_argument("--out",type=Path,required=True,help="output directory for certified archive & receipt")
    ps.add_argument("--publisher",default="local")
    ps.add_argument("--release",default="1.0.0")
    ps.add_argument("--seed",type=int,default=20260452)
    return p


def run(a):
    c = a.command
    if c == "init":
        return compiler.init_cartridge_source(
            a.out, publisher=a.publisher, name=a.name, version=a.release,
            sdk_target=a.sdk_target, domain=a.domain, license_name=a.license_name,
        )
    if c == "compile":
        return compiler.compile_to_osc_source(
            a.src, a.out, publisher=a.publisher, name=a.name, version=a.release,
            sdk_target=a.sdk_target, domain=a.domain, license_name=a.license_name,
            include_tests=a.include_tests, build_zip=a.build_zip,
        )
    if c in ("build","pack"):
        fn = formats.build if c=="build" else formats.pack
        return dict(path=str(a.out),sha256=fn(a.src,a.out))
    if c=="migrate":
        from .migrate import migrate
        return migrate(a.src,a.out,publisher=a.publisher,name=a.name,version=a.release,
                       reflex=a.reflex,model=a.model,revision=a.revision,contract=a.contract)
    if c=="validate":
        with catalog.unpacked(a.src) as (m,root):
            return dict(id=catalog.identity(m),version=m["version"],manifest_sha256=formats.sha(root/"manifest.json"),
                        cards=m["cards_count"],mode=m["mode"],integrity="pass",behavior="untested")
    if c=="index":
        return catalog.build_index(a.directory,a.sequence)
    if c=="keygen":
        return signing.keygen(a.private,a.public)
    if c=="sign":
        return signing.sign(a.index,a.private,a.out)
    if c=="fingerprint":
        return dict(fingerprint=signing.fingerprint(a.public))
    if c=="check-output":
        return runtime.validate_output(sys.stdin.read((1<<20)+1),a.contract,a.recipe)
    if c=="probe":
        if a.probe_target=="blender-barriers":
            from .probers.blender_barriers import run_blender_barrier_probe
            return run_blender_barrier_probe(a.blender, a.out, publisher=a.publisher, version=a.release)
        if a.probe_target=="sensor-discovery":
            from .probers.sensor_discovery import run_blender_sensor_discovery
            return run_blender_sensor_discovery(a.blender, a.out, publisher=a.publisher, version=a.release, seed=a.seed)
        raise ValueError(f"Unknown probe target: {a.probe_target}")
    if c=="mcp":
        from .adapters.mcp_server import serve_stdio
        return {"exit": serve_stdio(a.home)}
    with session(a.home) as db:
        if c=="source":
            if a.action=="list":
                return [db.describe_source(p) for p in sorted(db.sources)]
            return db.source(a.publisher,a.directory,pin=a.sha256,public=getattr(a,"public",None),
                             fingerprint=getattr(a,"fingerprint",None),refresh=a.action=="refresh")
        if c=="available":
            return db.available()
        if c=="install":
            return db.install(a.name,file=a.file,pin=a.sha256)
        if c=="update":
            return db.update(a.name,a.dry_run)
        if c=="list":
            return db.listing(a.cached)
        if c=="show":
            return db.show(a.name)
        if c=="uninstall":
            return db.uninstall(a.name)
        if c=="rollback":
            return db.rollback(a.name)
        if c=="verify":
            catalog.need(bool(a.name)!=a.all, "Choose a name or --all")
            return db.verify(a.name,a.cached)
        if c=="search":
            return db.search(a.name,a.query,a.limit)
        if c=="plan":
            return db.plan(a.name,model=a.model,revision=a.revision,contract=a.contract,allow_reflex=a.allow_reflex)
        if c=="lock":
            data = db.snapshot()
            catalog.new_file(a.out,catalog.encoded(data))
            return dict(path=str(a.out),sha256=formats.sha(a.out),packages=len(data["packages"]))
        if c=="restore":
            return db.restore(catalog.decode(catalog.readfile(a.file,32<<20)))
        raise ValueError("Unknown command")


def main(argv=None):
    a = parser().parse_args(argv)
    if a.command == "mcp":
        from .adapters.mcp_server import serve_stdio
        return serve_stdio(a.home)
    try:
        result = run(a)
        print(json.dumps(result,indent=None if a.json else 2,sort_keys=True,allow_nan=False))
        return 1 if a.command=="check-output" and not result["ok"] else 0
    except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError,OverflowError,RuntimeError) as exc:
        print(json.dumps({"error":str(exc)}),file=sys.stderr)
        return 2
