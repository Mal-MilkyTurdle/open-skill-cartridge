"""Optimal Sperner Intervention Schedules & Blind-Spot Accounting (KF09 + Creativity 01).

Provides:
- Provably optimal 5-mask pairwise-separating design for 8 binary controls
  (Sperner lower bound: C(4, 2) = 6 < 8 => 5 is the worst-case minimum for all
  148 normalized nonconstant up-to-2-input Boolean interactions, mean 2.01 probes).
- Disjoint tied-optimal second-round escalation (`Creativity 01` finding):
  reordering the same 5 masks adds 0 new 3-way/4-way coverage, whereas selecting a
  strictly disjoint tied-optimal schedule lifts 3-way coverage from 252 -> ~332/392
  and 4-way coverage from 345 -> ~554/1,050 while preserving optimal 2-way cost (297).
- Explicit higher-order blind-spot disclosure (`find_blind_spot`) so every receipt
  records its exact epistemic horizon.
- Fail-closed blinded post-focal slot calibration (`calibrate_post_focal_slot`).

Pure Python 3.11+ standard library, zero external dependencies.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from functools import lru_cache
from itertools import combinations, permutations
from math import comb
from typing import Any


def _separates(columns: tuple[int, ...]) -> bool:
    return all((a & b) and (a & ~b) and (b & ~a) for a, b in combinations(columns, 2))


def _rows(columns: tuple[int, ...], n_rows: int = 5) -> tuple[int, ...]:
    return tuple(
        sum(((col >> t) & 1) << j for j, col in enumerate(columns))
        for t in range(n_rows)
    )


def enumerate_two_way_laws(num_switches: int = 8) -> list[bytes]:
    """Enumerate all distinct normalized (f(0) == 0) nonconstant up-to-2-input Boolean laws."""
    if not (2 <= num_switches <= 8):
        raise ValueError("Expected 2 <= num_switches <= 8")
    size = 1 << num_switches
    funcs: set[bytes] = set()
    for i, j in combinations(range(num_switches), 2):
        for table in range(2, 16, 2):
            funcs.add(
                bytes((table >> (((m >> i) & 1) + 2 * ((m >> j) & 1))) & 1 for m in range(size))
            )
    return sorted(funcs)


def _caught_k_way(order: tuple[int, ...] | list[int], k: int, num_switches: int = 8) -> set[tuple[int, int]]:
    limit = 1 << num_switches
    return {
        (group, m & group)
        for group in range(1, limit)
        if group.bit_count() == k
        for m in order
        if m & group
    }


@lru_cache(maxsize=1)
def sperner_two_way_design() -> list[int]:
    """Return the deterministic optimal 5-mask equal-weight design for 8 switches.

    Guarantees all 4 pairwise patterns (00, 01, 10, 11) with mask 0 across all 28
    switch pairs, achieving 148/148 coverage and minimum uniform-family cost (297).
    """
    codes = [x for x in range(32) if x.bit_count() == 3]

    def unanswered(masks: tuple[int, ...]) -> int:
        cols = tuple(sum(((v >> j) & 1) << t for t, v in enumerate(masks)) for j in range(8))
        u = cols.count(0)
        total = u
        for a, b in combinations(cols, 2):
            seen = sum(bool(x) for x in (a & b, a & ~b, b & ~a))
            total += (1 << (3 - seen)) - 1 - int(not a) - int(not b)
        return total

    assert comb(4, 2) < 8
    cache: dict[tuple[int, ...], int] = {}

    def cost(order: tuple[int, ...]) -> int:
        total = 0
        for i in range(5):
            key = tuple(sorted(order[:i]))
            if key not in cache:
                cache[key] = unanswered(key)
            total += cache[key]
        return total

    candidates = (
        p
        for cols in combinations(codes, 8)
        if _separates(cols)
        for p in permutations(_rows(cols, 5))
    )
    return list(min(candidates, key=lambda p: (cost(p), p)))


@lru_cache(maxsize=1)
def sperner_escalation_pair() -> dict[str, Any]:
    """Return the primary 5-mask plan plus the best strictly disjoint tied-optimal Round-2 plan.

    Directly implements the Creativity-01 finding: reordering the primary 5 masks adds
    0 new 3-way/4-way coverage, while choosing a strictly disjoint tied-optimal plan
    (cost 297) dramatically expands 3-way and 4-way coverage without sacrificing 2-way optimality.
    """
    laws = enumerate_two_way_laws(8)
    codes = [x for x in range(32) if x.bit_count() == 3]
    primary = tuple(sperner_two_way_design())
    primary_set = set(primary)

    def law_cost(order: tuple[int, ...]) -> int:
        return sum(next(i for i, m in enumerate(order, 1) if f[m]) for f in laws)

    min_cost = law_cost(primary)
    primary_3 = _caught_k_way(primary, 3, 8)
    primary_4 = _caught_k_way(primary, 4, 8)

    best_secondary: tuple[int, ...] | None = None
    best_score: tuple[int, int, tuple[int, ...]] | None = None
    disjoint_tied_count = 0

    for chosen in combinations(codes, 8):
        if not _separates(chosen):
            continue
        base_rows = _rows(chosen, 5)
        if not primary_set.isdisjoint(base_rows):
            continue
        u3 = len(primary_3 | _caught_k_way(base_rows, 3, 8))
        u4 = len(primary_4 | _caught_k_way(base_rows, 4, 8))
        for order in permutations(base_rows):
            if law_cost(order) == min_cost:
                disjoint_tied_count += 1
                key = (-u3, -u4, order)
                if best_score is None or key < best_score:
                    best_score = key
                    best_secondary = order

    if best_secondary is None:
        raise RuntimeError("Expected at least one disjoint tied-optimal Sperner schedule")

    union_3 = len(primary_3 | _caught_k_way(best_secondary, 3, 8))
    union_4 = len(primary_4 | _caught_k_way(best_secondary, 4, 8))
    return {
        "num_switches": 8,
        "minimum_worst_case_extra": 5,
        "primary": list(primary),
        "secondary": list(best_secondary),
        "disjoint_masks": True,
        "disjoint_tied_optimal_count": disjoint_tied_count,
        "primary_cost_on_148": min_cost,
        "secondary_cost_on_148": min_cost,
        "three_way_coverage": {
            "primary": len(primary_3),
            "union": union_3,
            "added": union_3 - len(primary_3),
            "total": comb(8, 3) * 7,
        },
        "four_way_coverage": {
            "primary": len(primary_4),
            "union": union_4,
            "added": union_4 - len(primary_4),
            "total": comb(8, 4) * 15,
        },
    }


def find_blind_spot(masks: list[int], num_switches: int = 8, order_k: int = 3) -> dict[str, Any] | None:
    """Find the first higher-order (default 3-way) interaction completely missed by [0] + masks."""
    limit = 1 << num_switches
    tested = [0] + list(masks)
    for bits in combinations(range(num_switches), order_k):
        values = [sum(((m >> b) & 1) << p for p, b in enumerate(bits)) for m in range(limit)]
        unused = sorted(set(values) - {values[t] for t in tested})
        if unused:
            h = unused[0]
            return {
                "order_k": order_k,
                "bits_lsb_first": list(bits),
                "match": h,
                "first_working_mask": values.index(h),
                "true_witnesses": values.count(h),
            }
    return None


def calibrate_post_focal_slot(
    a: tuple[bool, ...] | list[bool],
    b: tuple[bool, ...] | list[bool],
    masks: list[int],
    ask: Callable[[int], tuple[bool, ...] | list[bool]],
) -> tuple[int | None, int]:
    """Fail-closed blinded slot discriminator using post-focal interventions.

    Given two baseline readings `a` and `b` where exactly 2 of 3 anonymous slots
    differ (`varied`), replay `a` with downstream masks until exactly 1 varied slot
    flips — identifying it as the *later* slot and returning the *other* varied slot
    as the focal immediate slot. Returns `(None, probes_used)` on locked, ambiguous,
    or out-of-contract observations.
    """
    if len(a) != 3 or len(b) != 3 or any(type(x) is not bool for x in (*a, *b)):
        return None, 0
    varied = {i for i in range(3) if a[i] != b[i]}
    if len(varied) != 2:
        return None, 0
    for n, m in enumerate(masks, 1):
        c = ask(m)
        if len(c) != 3 or any(type(x) is not bool for x in c):
            return None, n
        changes = {i for i in range(3) if a[i] != c[i]}
        if not changes:
            continue
        if len(changes) != 1 or not changes <= varied:
            return None, n
        return next(iter(varied - changes)), n
    return None, len(masks)


def audit_design(masks: list[int] | None = None) -> dict[str, Any]:
    """Verify 148/148 two-way optimality, Sperner lower bound, and blind spots."""
    chosen = list(masks) if masks is not None else sperner_two_way_design()
    laws = enumerate_two_way_laws(8)
    depths = Counter()
    for f in laws:
        d = next((t for t, m in enumerate(chosen, 1) if f[m]), 0)
        depths[d] += 1
    cost = sum((t or len(chosen)) * n for t, n in depths.items())
    return {
        "masks": chosen,
        "family_size": len(laws),
        "identified": len(laws) - depths[0],
        "unknown": depths[0],
        "probes_sum": cost,
        "mean_extra": round(cost / len(laws), 6),
        "first_hit": {str(t) if t else "miss": n for t, n in sorted(depths.items())},
        "sperner_width_at_4": comb(4, 2),
        "minimum_worst_case_extra": 5,
        "blind_spot": find_blind_spot(chosen, 8, 3),
        "three_way_covered": len(_caught_k_way(chosen, 3, 8)),
        "four_way_covered": len(_caught_k_way(chosen, 4, 8)),
    }
