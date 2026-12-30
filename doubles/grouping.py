"""Decides which faces belong to the same person.

Average-linkage clustering over cosine similarity, with two hard rules:
  * two faces in the same photo are never the same person
  * two people the user has confirmed are never merged
"""

from dataclasses import dataclass, field

import numpy as np

# OpenCV publishes 0.363 as SFace's same-person threshold for one pair. Groups
# compare averages over many pairs, and wrongly mixing two people is worse here
# than leaving one person in two groups, so this is a little stricter.
DEFAULT_THRESHOLD = 0.40


@dataclass
class Unit:
    """Faces already known to belong together (often just one face)."""

    embeddings: np.ndarray  # (n, d), L2-normalised
    photos: set = field(default_factory=set)
    person_id: int | None = None
    confirmed: bool = False


def group(units: list[Unit], threshold: float = DEFAULT_THRESHOLD) -> list[list[int]]:
    """Return lists of unit indexes, one list per person."""
    n = len(units)
    if n == 0:
        return []
    counts = np.array([len(u.embeddings) for u in units], dtype=np.float32)
    # The mean of all pairwise cosines between two groups equals the dot product
    # of their mean vectors, so each group only needs its vector sum.
    sums = np.stack([u.embeddings.sum(axis=0) for u in units]).astype(np.float32)
    means = sums / counts[:, None]
    sim = means @ means.T
    np.fill_diagonal(sim, -np.inf)

    confirmed = np.array([u.confirmed for u in units])
    sim[np.ix_(confirmed, confirmed)] = -np.inf
    by_photo: dict = {}
    for i, u in enumerate(units):
        for p in u.photos:
            by_photo.setdefault(p, []).append(i)
    for members in by_photo.values():
        sim[np.ix_(members, members)] = -np.inf

    groups = [[i] for i in range(n)]
    blocked = np.isneginf(sim)
    best = sim.argmax(axis=1)
    best_sim = sim[np.arange(n), best]

    while True:
        a = int(best_sim.argmax())
        if best_sim[a] < threshold:
            break
        b = int(best[a])
        groups[a] += groups[b]
        groups[b] = []
        sums[a] += sums[b]
        counts[a] += counts[b]
        means[a] = sums[a] / counts[a]
        blocked[a] |= blocked[b]
        blocked[:, a] = blocked[a]
        blocked[b] = True
        blocked[:, b] = True

        row = means @ means[a]
        row[blocked[a]] = -np.inf
        sim[a] = row
        sim[:, a] = row
        sim[b] = -np.inf
        sim[:, b] = -np.inf

        # Only rows whose best partner was a or b (or a itself) need a rescan.
        stale = np.flatnonzero((best == a) | (best == b))
        stale = np.union1d(stale, [a, b])
        best[stale] = sim[stale].argmax(axis=1)
        best_sim[stale] = sim[stale, best[stale]]
        better = row > best_sim
        best[better] = a
        best_sim[better] = row[better]

    return [g for g in groups if g]
