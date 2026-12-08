"""What the request log teaches: each connector's track record.

Tie strength says whether two people know each other. Responsiveness says whether a given
connector tends to act when asked. Splitting the two lets a handful of yes/no answers about
one connector improve every route through them.

Each connector has a Beta(accepted, declined) estimate starting from the config prior.
factor = posterior mean / prior mean, clamped. It is exactly 1.0 until there is data, so
with an empty log, route scores equal the brief's plain product of weights.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Iterable

from .config import Config
from .store import Request


@dataclass(frozen=True)
class Track:
    person_id: str
    accepted: int
    declined: int
    mean: float
    factor: float


def responsiveness(requests: Iterable[Request], cfg: Config) -> dict[str, Track]:
    rc = cfg.responsiveness
    a0, b0 = rc.prior
    prior_mean = a0 / (a0 + b0)
    acc, dec = Counter(), Counter()
    for r in requests:
        if not r.connector_id:
            continue
        if r.status in rc.accepted_statuses:
            acc[r.connector_id] += 1
        elif r.status in rc.declined_statuses:
            dec[r.connector_id] += 1
    out = {}
    for pid in set(acc) | set(dec):
        a, d = acc[pid], dec[pid]
        mean = (a0 + a) / (a0 + b0 + a + d)
        factor = min(rc.max_factor, max(rc.min_factor, mean / prior_mean))
        out[pid] = Track(pid, a, d, mean, factor)
    return out
