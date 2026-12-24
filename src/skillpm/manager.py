"""Single-user local store. One locked state pointer and immutable, digest-addressed releases."""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import tempfile

from . import catalog as cat, formats as fmt, reprobe as reprobe_mod, runtime
from .catalog import need

MAX_STATE = 32 << 20


@contextmanager
def _exclusive(path):
    """OS-released advisory lock. Never remove the lock file while the store exists."""
    if path.exists() or path.is_symlink():
        cat.plain(path)
        need(path.is_file(), "Invalid lock path")
    with path.open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("Store busy or locking unavailable. Retry later.") from exc
        try:
            yield
        finally:
            if os.name == "nt":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


@contextmanager
def session(home):
    """Use one session per transaction. An exception abandons all pending activations."""
    root = Path(home).expanduser().absolute()
    for path in (root, root/"keys", root/"objects"):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        cat.plain(path)
    with _exclusive(root/".lock"):
        db = Store(root)
        yield db
        db._commit()


class Store:
    def __init__(self, root):
        self.home = root
        self.file = root/"state.json"
        if self.file.exists() or self.file.is_symlink():
            state = cat.decode(cat.readfile(self.file, MAX_STATE))
        else:
            state = dict(format="osc-state-1", generation=0, active={}, releases={}, sources={}, undo={})
        need(state.get("format") == "osc-state-1" and type(state.get("generation")) is int and
             all(isinstance(state.get(k),dict) for k in ("active","releases","sources","undo")),
             "Unrecognized state")
        self.state = state
        self.active = state["active"]
        self.releases = state["releases"]
        self.sources = state["sources"]
        self.undo = state["undo"]
        self.initial = cat.encoded(state)

    def _commit(self):
        if cat.encoded(self.state) == self.initial:
            return
        self.state["generation"] += 1
        data = cat.encoded(self.state)
        need(len(data) <= MAX_STATE,"Store metadata limit reached")
        fd, name = tempfile.mkstemp(dir=self.home, prefix=".pending-")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.file)
        finally:
            Path(name).unlink(missing_ok=True)

    def source(self, pub, directory=None, *, pin=None, public=None, fingerprint=None, refresh=False):
        fmt.slug(pub)
        previous = self.sources.get(pub)
        if refresh:
            need(previous, "Unknown publisher")
            cat.check_source(pub, previous)
            directory = directory or previous["dir"]
        else:
            need(directory and not previous, "Need new publisher and source directory")
            need(not any(n.startswith(pub+"/") for n in self.releases),
                 "An explicit local import already owns that namespace. Use a separate home.")
        rec = cat.approve(directory, pin, public, fingerprint, previous=previous)
        need(pub == rec["index"]["publisher"], "Unexpected publisher")
        if rec["trust"] == "ed25519":
            dest = self.home/"keys"/(rec["fingerprint"]+".pem")
            if not dest.exists():
                cat.new_file(dest, cat.readfile(Path(rec["public"]), 16384))
            cat.plain(dest)
            rec["public"] = str(dest)
        cat.check_source(pub, rec)
        self.sources[pub] = rec
        return self.describe_source(pub)

    def describe_source(self, pub):
        rec = self.sources[pub]
        idx = cat.check_source(pub, rec)
        return dict(publisher=pub, sequence=idx["sequence"], trust=rec["trust"],
                    fingerprint=rec.get("fingerprint"), sha256=rec["sha256"],
                    path=rec["dir"], packages=len(idx["packages"]))

    def _offers(self):
        offers = {}
        for pub, rec in self.sources.items():
            for entry in cat.check_source(pub, rec)["packages"]:
                offers.setdefault(pub+"/"+entry["name"], {})[entry["version"]] = entry
        return offers

    def available(self):
        return [dict(id=q, versions=sorted(rows,key=fmt.version), latest=max(rows,key=fmt.version))
                for q,rows in sorted(self._offers().items())]

    @staticmethod
    def resolve(ref, pool, *, allow_version=False):
        name, ver = cat.parse_ref(ref)
        need(allow_version or ver is None, "This command takes a name without @version")
        keys = [q for q in pool if q==name or q.split("/")[1]==name]
        need(keys, f"Unknown package {name}")
        need(len(keys)==1, f"Ambiguous name {name}. Include publisher/name.")
        return keys[0], ver

    def _read(self, q, v):
        meta = self.releases[q][v]
        h = cat.digest(meta["manifest_sha256"])
        obj = self.home/"objects"/h
        m = fmt.verify(obj)
        need(fmt.sha(obj/"manifest.json")==h and cat.identity(m)==q and m["version"]==v,
             "Cached manifest no longer matches the installed release")
        if meta["source"] != "file":
            pub, name = q.split("/")
            rec = self.sources[pub]
            cat.check_source(pub,rec)
            need(rec["history"].get(name+"@"+v)==h, "Publisher binding mismatch")
        return m, obj

    def current(self, name):
        q,_ = self.resolve(name, self.active)
        return self._read(q, self.active[q])

    def _local_verification(self, manifest_sha: str) -> dict | None:
        vfile = self.home / "verifications" / f"{cat.digest(manifest_sha)}.json"
        if not vfile.is_file():
            return None
        return cat.decode(cat.readfile(vfile, MAX_STATE))

    def _save_verification(self, manifest_sha: str, receipt: dict) -> Path:
        vdir = self.home / "verifications"
        vdir.mkdir(mode=0o700, parents=True, exist_ok=True)
        cat.plain(vdir)
        dest = vdir / f"{cat.digest(manifest_sha)}.json"
        data = cat.encoded(receipt)
        fd, name = tempfile.mkstemp(dir=vdir, prefix=".ver-")
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, dest)
        finally:
            Path(name).unlink(missing_ok=True)
        return dest

    def _describe(self, q, v):
        row = dict(id=q, version=v, active=self.active.get(q)==v, **self.releases[q][v])
        rec = self._local_verification(row["manifest_sha256"])
        if rec is not None:
            row["behavior"] = rec.get("behavior", "untested")
            row["tested_sdk"] = rec.get("tested_sdk")
            row["stale_dependents"] = rec.get("stale_dependents", [])
            row["known_blind_spots"] = rec.get("known_blind_spots", [])
        return row

    def listing(self, cached=False):
        if cached:
            return [self._describe(q,v) for q in sorted(self.releases)
                    for v in sorted(self.releases[q],key=fmt.version)]
        return [self._describe(q,v) for q,v in sorted(self.active.items())]

    def show(self, name):
        m, obj = self.current(name)
        q = cat.identity(m)
        return dict(**self._describe(q,m["version"]), path=str(obj), manifest=m,
                    retained=sorted(self.releases[q],key=fmt.version))

    def verify(self, name=None, cached=False):
        rows = self.listing(cached)
        if name is not None:
            q,_ = self.resolve(name,self.releases if cached else self.active)
            rows = [r for r in rows if r["id"]==q]
        for r in rows:
            self._read(r["id"],r["version"])
        behaviors = {r.get("behavior", "untested") for r in rows}
        if not rows or behaviors == {"untested"}:
            agg_behavior = "untested"
        elif "falsified" in behaviors:
            agg_behavior = "falsified"
        elif "drifted" in behaviors:
            agg_behavior = "drifted"
        elif behaviors == {"verified_local"}:
            agg_behavior = "verified_local"
        else:
            agg_behavior = "mixed"
        return dict(integrity="pass", behavior=agg_behavior, count=len(rows), packages=rows)

    def _record(self, q, ver, path, h, meta):
        versions = self.releases.setdefault(q,{})
        if ver in versions:
            need(versions[ver]["manifest_sha256"]==h, "Release conflict. Bump the package version.")
        obj = self.home/"objects"/cat.digest(h)
        if not obj.exists() and not obj.is_symlink():
            path.rename(obj)
        # Keep the original receipt unless a user now supplies an independent pin.
        if ver not in versions or (meta.get("pinned") and not versions[ver].get("pinned")):
            versions[ver] = dict(manifest_sha256=h, **meta)
        self._read(q,ver)
        return self._describe(q,ver)

    def _stage(self, source, *, offer=None, pin=None, expected=None):
        """Copy then verify so the archive used is the exact one we hashed."""
        source = Path(source)
        cat.plain(source)
        with tempfile.TemporaryDirectory(dir=self.home, prefix=".stage-") as td:
            folder = Path(td)/"tree"
            if source.is_dir():
                need(offer is None, "Expected an archive")
                m = fmt.unpack(source, folder)
                file_hash = None
            else:
                need(source.is_file(), "Expected regular file or cartridge directory")
                copy = Path(td)/"archive.zip"
                limit = offer["bytes"] if offer else fmt.MAX_ARCHIVE
                total = 0
                with source.open("rb") as src, copy.open("xb") as dst:
                    while chunk := src.read(1024**2):
                        total += len(chunk)
                        need(total <= limit, "Archive exceeds expected size")
                        dst.write(chunk)
                file_hash = fmt.sha(copy)
                if offer:
                    need(total == limit and file_hash==offer["sha256"], "Archive does not match catalog")
                if pin is not None:
                    need(cat.digest(pin)==file_hash, "Archive pin mismatch")
                m = fmt.unpack(copy,folder)
            q, v, pub = cat.identity(m), m["version"], cat.publisher(m)
            h = fmt.sha(folder/"manifest.json")
            if offer:
                need((q,v,h)==(expected,offer["version"],offer["manifest_sha256"]),
                     "Archive identity or manifest mismatch")
                rec = self.sources[pub]
                meta = dict(source=rec["trust"], catalog_sha256=rec["sha256"], archive_sha256=file_hash)
            else:
                need(pub not in self.sources,"This publisher is managed. Install by catalog name.")
                if pin is not None and file_hash is None:
                    need(cat.digest(pin)==h, "Manifest pin mismatch")
                meta = dict(source="file", pinned=pin is not None, archive_sha256=file_hash)
            if q in self.active:
                need(fmt.version(v) >= fmt.version(self.active[q]), "Explicit rollback required")
            return self._record(q,v,folder,h,meta)

    def _activate(self,q,v):
        prev = self.active.get(q)
        if prev and prev!=v:
            self.undo.setdefault(q,[]).append(prev)
        self.active[q] = v
        return self._describe(q,v)

    def _fetch(self, q, entry):
        rec = self.sources[q.split("/")[0]]
        if cat.is_remote_url(rec["dir"]):
            base_url = cat.validate_feed_url(rec["dir"])
            archive_url = f"{base_url}/{entry['archive']}"
            with tempfile.TemporaryDirectory(dir=self.home, prefix=".dl-") as td:
                tmp_zip = Path(td) / entry["archive"]
                got = cat.download_remote_file(archive_url, tmp_zip, entry["bytes"])
                need(got == entry["bytes"], "Downloaded archive size does not match catalog")
                self._stage(tmp_zip, offer=entry, expected=q)
            return
        directory = Path(rec["dir"])
        cat.plain(directory)
        self._stage(directory / entry["archive"], offer=entry, expected=q)

    def install(self, ref=None, *, file=None, pin=None):
        need((file is None)!=(ref is None),"Choose one catalog name or --file PATH")
        if file is not None:
            row = self._stage(file,pin=pin)
            return self._activate(row["id"],row["version"])
        need(pin is None, "Catalog entries are already pinned")
        offers = self._offers()
        q,v = self.resolve(ref, offers, allow_version=True)
        v = v or max(offers[q],key=fmt.version)
        need(v in offers[q], "Release absent from approved index")
        self._fetch(q,offers[q][v])
        return self._activate(q,v)

    def update(self,name=None,dry_run=False):
        offers = self._offers()
        keys = [self.resolve(name,self.active)[0]] if name else sorted(self.active)
        changes, skipped = [], []
        for q in keys:
            old = self.active[q]
            self._read(q,old)
            if q not in offers:
                skipped.append(q)
                continue
            new = max(offers[q], key=fmt.version)
            if fmt.version(new)>fmt.version(old):
                changes.append(dict(id=q, previous=old, version=new))
        if not dry_run:
            for row in changes:
                self._fetch(row["id"],offers[row["id"]][row["version"]])
            for row in changes:
                self._activate(row["id"],row["version"])
        return dict(dry_run=dry_run, changes=changes, without_offer=skipped)

    def rollback(self, name):
        q,v = self.resolve(name,self.active,allow_version=True)
        stack = self.undo.get(q,[])
        implicit = v is None
        if implicit:
            need(stack,"No earlier activation recorded")
            v = stack[-1]
        else:
            need(v in self.releases[q] and fmt.version(v)<fmt.version(self.active[q]),
                 "Choose a lower retained release")
        self._read(q,v)
        self.undo[q] = stack[:-1] if implicit else []
        self.active[q] = v
        return self._describe(q,v)

    def uninstall(self, name):
        q,_ = self.resolve(name,self.active)
        v = self.active.pop(q)
        self.undo.pop(q,None)
        return dict(deactivated=q,version=v,cache_retained=True)

    def snapshot(self):
        self.verify()
        return {"format":"osc-lock-1","packages":[
            {k:r[k] for k in ("id","version","manifest_sha256")} for r in self.listing()]}

    def restore(self, data):
        need(type(data) is dict and set(data)=={"format","packages"} and data["format"]=="osc-lock-1"
             and type(data["packages"]) is list, "Invalid version lock")
        targets = {}
        for r in data["packages"]:
            need(type(r) is dict and set(r)=={"id","version","manifest_sha256"} and type(r["id"]) is str,
                 "Invalid lock row")
            q,ver = cat.parse_ref(r["id"],full=True)
            v = r["version"]
            fmt.version(v)
            need(ver is None and q not in targets and v in self.releases.get(q,{}),
                 "Unknown, duplicate or unavailable locked release")
            _, obj = self._read(q,v)
            need(obj.name == cat.digest(r["manifest_sha256"]), "Version lock digest mismatch")
            targets[q] = v
        for q in targets:
            self.undo.pop(q,None)
        self.active.update(targets)
        return dict(restored=sorted(targets),unrelated_unchanged=True)

    def reprobe(self, name, *, binary=None, xml_path=None, rounds=1):
        m, obj = self.current(name)
        receipt = reprobe_mod.reprobe_directory(obj, m, binary=binary, xml_path=xml_path, rounds=rounds)
        self._save_verification(obj.name, receipt)
        return receipt

    def falsify(self, name, *, binary=None, rounds=1, llm_url=None, llm_model="local"):
        m, obj = self.current(name)
        report = reprobe_mod.falsify_directory(
            obj, m, binary=binary, rounds=rounds, llm_url=llm_url, llm_model=llm_model,
        )
        if report["behavior"] == "falsified":
            existing = self._local_verification(obj.name) or {
                "schema": "osc-local-verification-1",
                "id": report["id"],
                "version": report["version"],
                "manifest_sha256": obj.name,
            }
            existing.update(
                behavior="falsified",
                reason="automated_skeptic_falsified",
                known_blind_spots=report["skeptic_report"].get("known_blind_spots", []),
            )
            self._save_verification(obj.name, existing)
        return report

    def plan(self, name, **kwargs):
        m,obj = self.current(name)
        result = runtime.plan(m,**kwargs)
        rec = self._local_verification(obj.name)
        behavior = rec.get("behavior", "untested") if rec else "untested"
        stale = rec.get("stale_dependents", []) if rec else []
        if behavior in ("drifted", "falsified") and result["use_reflex"]:
            result = dict(
                result,
                primary_mode="cards_only",
                use_reflex=False,
                reflex=None,
                reason="prior_drifted_or_falsified",
                needs_rebake=True,
            )
        selected = result["reflex"]
        return dict(**result, manifest_sha256=obj.name, cards_path=str(obj/fmt.CARDS),
                    reflex_path=str(obj/selected["path"]) if selected else None,
                    sdk_target=m["sdk_target"], behavior=behavior, stale_dependents=stale)

    def search(self, name, query, limit):
        m,obj = self.current(name)
        with (obj/fmt.CARDS).open("rb") as src:
            rows = [cat.decode(line) for line in src if line.strip()]
        return dict(id=cat.identity(m), version=m["version"], hits=runtime.search(rows,query,limit))
