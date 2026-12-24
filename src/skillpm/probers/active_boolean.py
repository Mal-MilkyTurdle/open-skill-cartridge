"""Disagreement-driven active Boolean experiment planner and OSC v0.2 rule compiler.

Derived from Kung Fu 05 (Autonomous Experiment Design):
- Chooses experiments by committee disagreement, single-variable contrast witnesses,
  and Hamming novelty without inspecting target application source code.
- Certifies learned rules against an independent exhaustive check before allowing
  promotion to an OSC v0.2 cartridge (`0` errors required; any mismatch quarantines).
- Pure Python 3.11+ standard library, deterministic, LF-only outputs.
"""
from __future__ import annotations

from collections.abc import Callable
import itertools as it
import json
from pathlib import Path
import random
from typing import Any

from skillpm import formats


def _members(bits: int):
    while bits:
        b = bits & -bits
        yield b.bit_length() - 1
        bits ^= b


def evaluate_rule(rule: dict[str, Any], x: int) -> bool:
    """Evaluate a compact DNF/CNF Boolean rule `{invert: bool, terms: [[mask, value], ...]}`."""
    hit = any((x & mask) == val for mask, val in rule["terms"])
    return (not hit) if rule["invert"] else hit


def render_rule(rule: dict[str, Any], labels: list[str]) -> str:
    """Render a learned Boolean rule back into human-readable API/control names."""
    terms = []
    for mask, val in rule["terms"]:
        lits = [
            (labels[k] if (val >> k) & 1 else f"NOT {labels[k]}")
            for k in range(len(labels))
            if (mask >> k) & 1
        ]
        terms.append("(" + " AND ".join(lits) + ")")
    if not terms:
        return "ALWAYS TRUE" if rule["invert"] else "ALWAYS FALSE"
    expr = " OR ".join(terms)
    return f"NOT ({expr})" if rule["invert"] else expr


class BooleanRuleLearner:
    """Active committee-disagreement learner over n Boolean inputs and m Boolean sensors."""

    def __init__(self, n: int, m: int, seed: int = 0):
        if not (1 <= n <= 12 and 1 <= m <= 8):
            raise ValueError("Expected 1 <= n <= 12 inputs and 1 <= m <= 8 sensors")
        self.n = n
        self.m = m
        self.N = 1 << n
        self.u = (1 << self.N) - 1
        self.rng = random.Random(seed)
        self.obs: dict[int, list[bool]] = {}
        self.tested = 0
        self.positive = [0] * m
        self.seen = [set() for _ in range(m)]
        self.cols = [sum(1 << x for x in range(self.N) if (x >> k) & 1) for k in range(n)]
        self.terms: list[tuple[int, int, int, int]] = []
        max_w = min(3, n)
        for w in range(1, max_w + 1):
            for ks in it.combinations(range(n), w):
                mask = sum(1 << k for k in ks)
                for pattern in it.product((0, 1), repeat=w):
                    rows = self.u
                    for k, on in zip(ks, pattern):
                        rows &= self.cols[k] if on else self.u ^ self.cols[k]
                    self.terms.append((w, rows, mask, sum(v << k for k, v in zip(ks, pattern))))
        self.anchors = list(range(self.N))
        self.rng.shuffle(self.anchors)
        self.proximity = [n + 1] * self.N
        self.rank = {x: i for i, x in enumerate(self.anchors)}

    def observe(self, x: int, ys: list[bool]) -> None:
        if x in self.obs or not (0 <= x < self.N) or len(ys) != self.m or any(type(v) is not bool for v in ys):
            raise ValueError("Invalid observation")
        self.obs[x] = list(ys)
        self.tested |= 1 << x
        for j, y in enumerate(ys):
            if y:
                self.positive[j] |= 1 << x
            for k in range(self.n):
                z = x ^ (1 << k)
                if z in self.obs and self.obs[z][j] != y:
                    self.seen[j].add(k)
        for z, d in enumerate(self.proximity):
            if d > 1:
                self.proximity[z] = min(d, (x ^ z).bit_count())

    def _pool(self, pos: int, neg: int):
        valid = [(w, r & pos, r, mask, val) for w, r, mask, val in self.terms if (r & pos) and not (r & neg)]
        covered = 0
        for _, s, _, _, _ in valid:
            covered |= s
        for x in _members(pos & ~covered):
            mask = (1 << self.n) - 1
            for k in range(self.n):
                trial = mask ^ (1 << k)
                if all((x ^ z) & trial for z in _members(neg)):
                    mask = trial
            r = self.u
            for k in _members(mask):
                r &= self.cols[k] if x & (1 << k) else self.u ^ self.cols[k]
            valid.append((mask.bit_count(), r & pos, r, mask, x & mask))
        return valid

    def _cover(self, pool, target: int, invert: bool, exp: float, rand: bool):
        left = target
        selected = []
        while left:
            best = -1.0
            ties = []
            for term in pool:
                w, hits, _, _, _ = term
                h = (hits & left).bit_count()
                if not h:
                    continue
                score = h / ((w + 0.25) ** exp)
                if score > best:
                    best = score
                    ties = [term]
                elif score == best:
                    ties.append(term)
            chosen = self.rng.choice(ties) if rand else ties[0]
            left &= ~chosen[1]
            selected.append(chosen)
        for term in selected[::-1]:
            covered = 0
            for other in selected:
                if other != term:
                    covered |= other[1]
            if covered == target:
                selected.remove(term)
        pred = 0
        for t in selected:
            pred |= t[2]
        if invert:
            pred ^= self.u
        rule = {"invert": invert, "terms": [[t[3], t[4]] for t in selected]}
        return sum(t[0] + 1 for t in selected), pred, rule

    def _fit(self, j: int, committee: bool):
        pos = self.positive[j]
        neg = self.tested ^ pos
        if not pos or not neg:
            return [(0, self.u if pos else 0, {"invert": bool(pos), "terms": []})]
        candidates = []
        for invert, target, off in [(False, pos, neg), (True, neg, pos)]:
            pool = self._pool(target, off)
            for exp in (1.0, 0.55, 1.55):
                candidates.append(self._cover(pool, target, invert, exp, False))
            if committee:
                for exp in (0.78, 1.0, 1.15, 1.5):
                    candidates.append(self._cover(pool, target, invert, exp, True))
        if any((bits & self.tested) != pos for _, bits, _ in candidates):
            raise ValueError("Inconsistent hypothesis")
        return sorted(candidates, key=lambda t: t[0])

    def summarize(self) -> list[dict[str, Any]]:
        return [self._fit(j, False)[0][2] for j in range(self.m)]

    def _novelty(self) -> int:
        return max((x for x in self.anchors if x not in self.obs), key=self.proximity.__getitem__)

    def choose_next(self) -> tuple[int, dict[str, Any]]:
        i = len(self.obs)
        if i == 0:
            return 0, {"why": "reference"}
        if i < min(6, self.N) or i % 7 == 0:
            return self._novelty(), {"why": "space_coverage"}
        groups = [self._fit(j, True) for j in range(self.m)]
        tables = [list(dict.fromkeys(t for _, t, _ in g)) for g in groups]

        neighbors: dict[int, list[tuple[int, int, int]]] = {}
        for j, group in enumerate(tables):
            main = group[0]
            for x, ys in self.obs.items():
                for k in range(self.n):
                    z = x ^ (1 << k)
                    if k not in self.seen[j] and z not in self.obs and bool((main >> z) & 1) != ys[j]:
                        neighbors.setdefault(z, []).append((x, k, j))

        scores = [0.0] * self.N
        for preds in tables:
            size = len(preds)
            if size < 2:
                continue
            tally = [0] * self.N
            for t in preds:
                for x in _members((t ^ preds[0]) & ~self.tested):
                    tally[x] += 1
            for x, f in enumerate(tally):
                scores[x] += 2 * f * (size - f) / (size * (size - 1))

        if neighbors and (i % 3 == 0 or max(scores) == 0):
            z = max(neighbors, key=lambda x: (scores[x], len(neighbors[x]), -self.rank[x]))
            x, k, j = neighbors[z][0]
            return z, {"why": "single_change_witness", "anchor": x, "variable": k, "sensor": j}
        if max(scores) > 0:
            z = max((x for x in self.anchors if x not in self.obs), key=lambda x: (scores[x], self.proximity[x]))
            return z, {"why": "committee_disagreement", "score": round(scores[z], 6)}
        return self._novelty(), {"why": "seek_counterexample"}


def discover_and_certify(
    *,
    operation: str,
    input_labels: list[str],
    sensor_labels: list[str],
    probe_fn: Callable[[int], list[bool]],
    judge_fn: Callable[[int], list[bool]] | None = None,
    budget: int = 128,
    seed: int = 42,
) -> dict[str, Any]:
    """Run active discovery up to `budget` calls, then independently certify all 2^n states.

    Quarantines if repeated-state drift occurs or if ANY state disagrees with learned rules.
    """
    n = len(input_labels)
    m = len(sensor_labels)
    max_states = 1 << n
    actual_budget = min(budget, max_states)
    learner = BooleanRuleLearner(n, m, seed=seed)
    history = []

    for step in range(1, actual_budget + 1):
        x, design = learner.choose_next()
        ys = [bool(v) for v in probe_fn(x)]
        learner.observe(x, ys)
        history.append({"step": step, "x": x, "y": ys, "design": design})

    rules = learner.summarize()
    evaluator = judge_fn or probe_fn

    drift_states: list[int] = []
    errors: list[int] = []
    for x in range(max_states):
        truth = [bool(v) for v in evaluator(x)]
        if x in learner.obs and truth != learner.obs[x]:
            drift_states.append(x)
        pred = [evaluate_rule(rules[j], x) for j in range(m)]
        if pred != truth:
            errors.append(x)

    certified = (len(drift_states) == 0) and (len(errors) == 0)
    rendered = [f"{sensor_labels[j]} = {render_rule(rules[j], input_labels)}" for j in range(m)]
    return {
        "operation": operation,
        "status": "certified" if certified else "quarantined",
        "certified": certified,
        "probes_used": actual_budget,
        "grid_size": max_states,
        "errors": len(errors),
        "first_error": errors[0] if errors else None,
        "drift_states": drift_states[:10],
        "rules": rules,
        "rendered_rules": rendered,
        "history_count": len(history),
    }


def export_certified_rules_to_cartridge(
    certifications: list[dict[str, Any]],
    out_zip: Path,
    *,
    publisher: str,
    name: str,
    version: str,
    sdk_target: str,
    domain: str,
    license_name: str = "Apache-2.0",
) -> dict[str, Any]:
    """Emit a deterministic OSC v0.2 `.cartridge.zip` from ONLY certified probe results."""
    promoted = [c for c in certifications if c.get("certified")]
    withheld = [c["operation"] for c in certifications if not c.get("certified")]
    if not promoted:
        raise ValueError("All probed operations were quarantined; refusing to emit cartridge")

    import tempfile

    with tempfile.TemporaryDirectory(prefix="osc-probe-") as td:
        src = Path(td) / "src"
        (src / "cards").mkdir(parents=True)
        header = {
            "spec_version": "0.2",
            "publisher": formats.slug(publisher),
            "name": formats.slug(name),
            "version": version,
            "sdk_target": sdk_target,
            "domain": domain,
            "license": license_name,
            "capabilities": ["active_probed_rules"],
        }
        cards = []
        for idx, cert in enumerate(promoted, start=1):
            op = cert["operation"]
            body = (
                f"Empirically certified Boolean behavior for `{op}` "
                f"({cert['probes_used']} active probes, {cert['grid_size']}/{cert['grid_size']} exact checks):\n"
                + "\n".join(f"- {ln}" for ln in cert["rendered_rules"])
            )
            cards.append({
                "id": f"probed_{idx}_{op}".lower().replace(".", "_"),
                "domain": domain,
                "kind": "api_rule",
                "title": f"Certified Behavior: {op}",
                "content": body,
                "symbols": [op],
                "source_file": "",
                "line_start": idx,
                "line_end": idx,
                "tags": ["active_probe", "certified"],
            })
        (src / "cartridge.json").write_bytes(
            (json.dumps(header, indent=2, sort_keys=True) + "\n").encode("utf-8")
        )
        (src / "cards" / "api_cards.jsonl").write_bytes(
            b"".join((json.dumps(c, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8") for c in cards)
        )
        digest = formats.build(src, Path(out_zip))
    return {
        "ok": True,
        "archive": str(out_zip),
        "sha256": digest,
        "promoted": [c["operation"] for c in promoted],
        "withheld": withheld,
    }
