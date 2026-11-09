"""The facets of a library: its books clustered by embedding, and how evenly they spread across the clusters."""

import math
import threading
from dataclasses import dataclass, replace

import numpy as np
import numpy.typing as npt

from ..models import Book
from .facet_names import facet_names
from .semantic_search import EmbeddingIndex, embedding_index

# Fewer embedded books than this and clusters mean nothing.
MIN_BOOKS = 16
MAX_FACETS = 10
# Every facet should be able to hold about this many books.
BOOKS_PER_FACET = 8
SAMPLES_PER_FACET = 3
KMEANS_ITERATIONS = 50

Matrix = npt.NDArray[np.float32]
Labels = npt.NDArray[np.intp]


@dataclass(frozen=True)
class Facet:
    rank: int  # 1 is the biggest facet; part of the facet's URL
    name: str
    size: int
    share: float
    book_ids: list[int]  # every book in the facet, closest to its centre first

    @property
    def sample_book_ids(self) -> list[int]:
        return self.book_ids[:SAMPLES_PER_FACET]


@dataclass(frozen=True)
class MapPoint:
    """A book on the 2D map of the library (both coordinates in -1..1)."""

    book_id: int
    x: float
    y: float
    facet: int  # the facet's rank


@dataclass(frozen=True)
class FacetMap:
    facets: list[Facet]  # biggest first
    book_count: int
    effective_facets: float  # how many equally sized facets give the same spread
    evenness: float  # effective_facets / len(facets): 1 is perfectly even, near 0 is one facet and crumbs
    points: list[MapPoint]

    def facet(self, rank: int) -> Facet | None:
        return self.facets[rank - 1] if 1 <= rank <= len(self.facets) else None


def _init_centroids(matrix: Matrix, k: int, rng: np.random.Generator) -> Matrix:
    """k-means++ seeding on cosine distance."""
    chosen = [int(rng.integers(len(matrix)))]
    nearest = 1.0 - matrix @ matrix[chosen[0]]
    for _ in range(1, k):
        weights = np.clip(nearest, 0.0, None) ** 2
        total = float(weights.sum())
        pick = int(rng.choice(len(matrix), p=weights / total)) if total > 0 else int(rng.integers(len(matrix)))
        chosen.append(pick)
        nearest = np.minimum(nearest, 1.0 - matrix @ matrix[pick])
    return matrix[chosen].copy()


def spherical_kmeans(
    matrix: Matrix, k: int, seed: int = 0, iterations: int = KMEANS_ITERATIONS
) -> tuple[Labels, Matrix]:
    """Cluster unit vectors by cosine similarity; returns each row's cluster and the unit-length centroids."""
    centroids = _init_centroids(matrix, k, np.random.default_rng(seed))
    labels = np.full(len(matrix), -1, dtype=np.intp)
    for _ in range(iterations):
        new_labels = np.argmax(matrix @ centroids.T, axis=1)
        if np.array_equal(new_labels, labels):
            break
        labels = new_labels
        for cluster in range(k):
            members = matrix[labels == cluster]
            if len(members) == 0:
                continue  # an empty cluster keeps its old centre
            centre = members.sum(axis=0)
            norm = float(np.linalg.norm(centre))
            if norm > 0:
                centroids[cluster] = centre / norm
    return labels, centroids


def silhouette(similarities: Matrix, labels: Labels, k: int) -> float:
    """Mean cosine silhouette of a clustering, from the precomputed book-to-book similarity matrix."""
    n = len(labels)
    member = np.zeros((n, k), dtype=np.float32)
    member[np.arange(n), labels] = 1.0
    sizes = member.sum(axis=0)
    if np.count_nonzero(sizes) < 2:
        return -1.0
    sums = similarities @ member  # per book: summed similarity to each cluster
    own = labels
    # Mean distance (1 - similarity) to the other members of the own cluster, excluding the book itself
    own_size = sizes[own]
    singleton = own_size <= 1
    a = np.where(singleton, 0.0, 1.0 - (sums[np.arange(n), own] - 1.0) / np.maximum(own_size - 1.0, 1.0))
    mean_distance = 1.0 - sums / np.maximum(sizes, 1.0)
    mean_distance[:, sizes == 0] = np.inf
    mean_distance[np.arange(n), own] = np.inf
    b = mean_distance.min(axis=1)
    scale = np.maximum(a, b)
    scores = np.where(singleton | (scale <= 0), 0.0, (b - a) / np.where(scale > 0, scale, 1.0))
    return float(scores.mean())


def effective_facets(sizes: list[int]) -> float:
    """exp(Shannon entropy) of the facet shares: the number of equally sized facets that would spread the same."""
    total = sum(sizes)
    shares = [size / total for size in sizes if size]
    return math.exp(-sum(share * math.log(share) for share in shares))


def build_facet_map(index: EmbeddingIndex) -> FacetMap | None:
    n = len(index.ids)
    if n < MIN_BOOKS:
        return None
    matrix = index.matrix
    similarities = matrix @ matrix.T
    best: tuple[float, Labels, Matrix] | None = None
    for k in range(2, min(MAX_FACETS, n // BOOKS_PER_FACET) + 1):
        labels, centroids = spherical_kmeans(matrix, k)
        score = silhouette(similarities, labels, k)
        if best is None or score > best[0]:
            best = (score, labels, centroids)
    if best is None:
        return None
    _, labels, centroids = best
    groups: list[Labels] = []
    for cluster in range(len(centroids)):
        rows = np.flatnonzero(labels == cluster)
        if len(rows):
            groups.append(rows[np.argsort(-(matrix[rows] @ centroids[cluster]))])
    # Biggest first; the rank (1-based) is the facet's identity in URLs
    groups.sort(key=len, reverse=True)
    facets = [
        Facet(rank, f"Facet {rank}", len(rows), len(rows) / n, [int(index.ids[row]) for row in rows])
        for rank, rows in enumerate(groups, start=1)
    ]
    rank_of_row = np.empty(n, dtype=np.intp)
    for rank, rows in enumerate(groups, start=1):
        rank_of_row[rows] = rank
    coords = plane_coordinates(matrix)
    points = [
        MapPoint(int(index.ids[row]), float(coords[row, 0]), float(coords[row, 1]), int(rank_of_row[row]))
        for row in range(n)
    ]
    effective = effective_facets([facet.size for facet in facets])
    return FacetMap(facets, n, effective, effective / len(facets), points)


def plane_coordinates(matrix: Matrix) -> Matrix:
    """The books flattened onto their two directions of greatest spread (PCA), scaled into -1..1."""
    centred = matrix - matrix.mean(axis=0)
    _, _, components = np.linalg.svd(centred, full_matrices=False)
    coords = centred @ components[:2].T
    if coords.shape[1] < 2:
        coords = np.hstack([coords, np.zeros((len(coords), 2 - coords.shape[1]), dtype=np.float32)])
    peak = float(np.abs(coords).max())
    return (coords / peak if peak > 0 else coords).astype(np.float32)


def name_facets(facet_map: FacetMap) -> FacetMap:
    """The same map with each facet named after its most distinctive words (one query for the books' text)."""
    ids = [book_id for facet in facet_map.facets for book_id in facet.book_ids]
    rows = {
        pk: f"{title or ''} {author or ''} {description or ''}"
        for pk, title, author, description in Book.objects.filter(pk__in=ids).values_list(
            "pk", "title", "author", "description"
        )
    }
    names = facet_names([[rows.get(book_id, "") for book_id in facet.book_ids] for facet in facet_map.facets])
    return replace(
        facet_map,
        facets=[replace(facet, name=name or facet.name) for facet, name in zip(facet_map.facets, names, strict=True)],
    )


class _Memo:
    """The facet map of the last index it saw (the index object only changes when an embedding does)."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.entry: tuple[EmbeddingIndex, FacetMap | None] | None = None


_memo = _Memo()


def library_facets() -> FacetMap | None:
    """The library's facets, or None with too few embedded books. Never writes and never calls the network."""
    index = embedding_index()
    with _memo.lock:
        entry = _memo.entry
    if entry is not None and entry[0] is index:
        return entry[1]
    facet_map = build_facet_map(index)
    if facet_map is not None:
        facet_map = name_facets(facet_map)
    with _memo.lock:
        _memo.entry = (index, facet_map)
    return facet_map


def clear_facets_cache() -> None:
    with _memo.lock:
        _memo.entry = None
