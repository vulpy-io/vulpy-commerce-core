#!/usr/bin/env python3
"""Re-embed a mem0_oss Qdrant collection into a new embedding dimension.

Why this exists
---------------
Up to Fox v0.7.59 the Vulpy image pointed mem0's embedder at the Vulpy gateway
(``vulpy-embed`` = titan-embed-text-v2, **1024 dims**). The v0.9.0 base changes
the default to a **local** llama.cpp nomic-embed-text-v1.5 server
(``127.0.0.1:8644``, **768 dims**) so memory content never leaves the machine.

A Qdrant collection has a fixed vector size, so the new embedder cannot write to
an existing 1024-dim collection. Upstream detects this and fails loudly
(``memory store dimension mismatch``), which is correct but leaves memory
unusable until the store is migrated. ``migrate_store.py`` cannot help: it is a
point-copy (id + vector + payload verbatim) with a hard 768-dim guard, so it
never re-embeds.

This tool re-embeds. It is deliberately staged and non-destructive:

  1. ``--dry-run`` (default) prints the source collection's dimension, count and
     how many points carry embeddable text. Changes nothing.
  2. ``--prepare`` builds ``<collection>__vulpy<dims>`` by re-embedding each
     point's payload text with the local embed server, preserving point ids and
     payloads verbatim, and copying any existing BM25 sparse vector as-is (the
     text is unchanged, so the sparse vector is still valid). Source untouched.
  3. ``--swap --yes`` snapshots the source (rollback path), replaces it with the
     re-embedded data, verifies counts, then drops the staging collection.

Run it inside the Fox container, where Qdrant and the embed server live:

    sudo -iu vulpy-commerce
    /app/hermes-agent/.venv/bin/python /usr/local/bin/vulpy-mem0-reembed.py --dry-run
    /app/hermes-agent/.venv/bin/python /usr/local/bin/vulpy-mem0-reembed.py --prepare
    /app/hermes-agent/.venv/bin/python /usr/local/bin/vulpy-mem0-reembed.py --swap --yes

Stop the gateway + WebUI first (or accept that writes during the swap land in
the old collection and are lost) — memory writes are the only writer.

Rollback: the snapshot printed by ``--swap`` can be restored with
``QdrantClient(...).recover_snapshot(collection, location=...)``; it lives in
the Qdrant storage directory inside the container's /data volume.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Dict, Iterable, List, Optional, Tuple

DEFAULT_QDRANT_URL = "http://127.0.0.1:6333"
DEFAULT_COLLECTION = "hermes"
DEFAULT_EMBED_URL = "http://127.0.0.1:8644/v1/embeddings"
DEFAULT_EMBED_MODEL = "nomic-embed-text-v1.5"
DEFAULT_TARGET_DIMS = 768
DEFAULT_BATCH = 16
DENSE_NAME = ""  # mem0 stores the dense vector under Qdrant's unnamed slot
SPARSE_NAME = "bm25"


def log(msg: str) -> None:
    print(msg, flush=True)


def warn(msg: str) -> None:
    print(f"WARN: {msg}", file=sys.stderr, flush=True)


def die(msg: str) -> "None":
    print(f"ERROR: {msg}", file=sys.stderr, flush=True)
    raise SystemExit(1)


# ---------------------------------------------------------------------------
# Embedding via the local llama.cpp OpenAI-compatible server
# ---------------------------------------------------------------------------


def embed_texts(
    texts: List[str],
    embed_url: str,
    model: str,
    *,
    timeout: float = 120.0,
    attempts: int = 4,
) -> List[List[float]]:
    """Embed a batch. The server has ``--sleep-idle-seconds``, so the first call
    after an idle period can take a while: retry with backoff instead of
    treating a slow wake as a failure."""
    payload = json.dumps({"model": model, "input": texts}).encode("utf-8")
    last: Optional[Exception] = None
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(
            embed_url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer fox-local",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            data = body.get("data")
            if not isinstance(data, list) or len(data) != len(texts):
                raise ValueError(f"unexpected embeddings response shape: {str(body)[:200]}")
            # Order by index when the server returns them out of order.
            if all(isinstance(d, dict) and "index" in d for d in data):
                data = sorted(data, key=lambda d: d["index"])
            return [d["embedding"] for d in data]
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as exc:
            last = exc
            if attempt < attempts:
                warn(f"embed attempt {attempt}/{attempts} failed ({exc}); retrying")
                time.sleep(min(2 ** attempt, 10))
    die(f"embedding failed after {attempts} attempts: {last}")


# ---------------------------------------------------------------------------
# Qdrant helpers
# ---------------------------------------------------------------------------


def dense_params(collection_info: Any) -> Any:
    """Return the dense VectorParams (handles named-vector dicts)."""
    params = collection_info.config.params.vectors
    if hasattr(params, "size"):
        return params
    if isinstance(params, dict):
        if DENSE_NAME in params:
            return params[DENSE_NAME]
        for value in params.values():
            if hasattr(value, "size"):
                return value
    return None


def sparse_names(collection_info: Any) -> List[str]:
    sparse = getattr(collection_info.config.params, "sparse_vectors", None) or {}
    return sorted(sparse.keys()) if isinstance(sparse, dict) else []


def scroll_all(client: Any, collection: str, *, with_vectors: bool) -> Iterable[Any]:
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=collection,
            limit=256,
            offset=offset,
            with_payload=True,
            with_vectors=with_vectors,
        )
        for point in points:
            yield point
        if offset is None:
            return


def split_vector(vector: Any) -> Tuple[Optional[List[float]], Optional[Any]]:
    """Split a point's vector into (dense, sparse) for named/unnamed shapes."""
    if hasattr(vector, "tolist"):
        return vector.tolist(), None
    if isinstance(vector, dict):
        return vector.get(DENSE_NAME), vector.get(SPARSE_NAME)
    if isinstance(vector, list):
        return vector, None
    return None, None


def point_text(payload: Dict[str, Any]) -> str:
    """The text mem0 embedded for this memory. ``data`` is what the dense
    vector is computed from; ``text_lemmatized`` is only the BM25 source."""
    for key in ("data", "text_lemmatized"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


# ---------------------------------------------------------------------------
# Modes
# ---------------------------------------------------------------------------


def connect(url: str) -> Any:
    try:
        from qdrant_client import QdrantClient
    except ImportError:
        die("qdrant_client is not importable — run this with /app/hermes-agent/.venv/bin/python")
    return QdrantClient(url=url)


def report(client: Any, collection: str, target_dims: int) -> Dict[str, Any]:
    try:
        info = client.get_collection(collection)
    except Exception as exc:  # noqa: BLE001 — surface the real client error
        die(f"cannot read collection {collection!r}: {exc}")
    dense = dense_params(info)
    if dense is None:
        die(f"collection {collection!r} has no dense vector — not a mem0 store?")
    dims = int(dense.size)
    count = int(client.count(collection, exact=True).count)

    embeddable = 0
    for point in scroll_all(client, collection, with_vectors=False):
        if point_text(point.payload or {}):
            embeddable += 1

    log(f"collection : {collection}")
    log(f"points     : {count}")
    log(f"dense dims : {dims}" + ("  (already at target)" if dims == target_dims else f"  -> will become {target_dims}"))
    log(f"distance   : {getattr(dense, 'distance', '?')}")
    log(f"sparse     : {', '.join(sparse_names(info)) or '(none)'}")
    log(f"embeddable : {embeddable}/{count} points carry text")
    if embeddable != count:
        warn(
            f"{count - embeddable} point(s) have no payload text and cannot be re-embedded — "
            "they will be SKIPPED by --prepare (reported again at the end)"
        )
    return {"dims": dims, "count": count, "embeddable": embeddable, "dense": dense}


def prepare(client: Any, args: argparse.Namespace, src: Dict[str, Any]) -> int:
    from qdrant_client import models as qm

    source, staging = args.collection, args.staging_collection
    if src["dims"] == args.target_dims:
        log(f"nothing to do: {source} is already {args.target_dims}-dim")
        return 0
    if src["embeddable"] == 0:
        die("no point carries embeddable text — refusing to build an empty staging collection")

    if client.collection_exists(staging):
        log(f"staging collection {staging} already exists — deleting and rebuilding")
        client.delete_collection(staging)

    dense = src["dense"]
    sparse_cfg = None
    if SPARSE_NAME in sparse_names(client.get_collection(source)):
        sparse_cfg = {SPARSE_NAME: qm.SparseVectorParams(modifier=qm.Modifier.IDF)}
        log(f"re-creating the {SPARSE_NAME} sparse slot (existing sparse vectors are copied verbatim)")
    client.create_collection(
        collection_name=staging,
        vectors_config=qm.VectorParams(
            size=args.target_dims,
            distance=getattr(dense, "distance", qm.Distance.COSINE),
            on_disk=bool(getattr(dense, "on_disk", False)),
        ),
        sparse_vectors_config=sparse_cfg,
    )
    log(f"created {staging} ({args.target_dims}-dim)")

    batch: List[Any] = []
    migrated = skipped = 0
    batch_texts: List[str] = []
    batch_meta: List[Tuple[Any, Dict[str, Any], Optional[Any]]] = []

    def flush() -> None:
        nonlocal migrated, batch, batch_texts, batch_meta
        if not batch_meta:
            return
        vectors = embed_texts(batch_texts, args.embed_url, args.embed_model)
        for (point_id, payload, sparse), vector in zip(batch_meta, vectors):
            if len(vector) != args.target_dims:
                die(
                    f"embed server returned a {len(vector)}-dim vector, expected "
                    f"{args.target_dims} — check --embed-model / --target-dims"
                )
            named: Dict[str, Any] = {DENSE_NAME: vector}
            if sparse is not None:
                named[SPARSE_NAME] = sparse
            batch.append(qm.PointStruct(id=point_id, vector=named, payload=payload))
        client.upsert(collection_name=staging, points=batch, wait=True)
        migrated += len(batch)
        log(f"  re-embedded {migrated}/{src['embeddable']}")
        batch, batch_texts, batch_meta = [], [], []

    for point in scroll_all(client, source, with_vectors=True):
        text = point_text(point.payload or {})
        if not text:
            skipped += 1
            continue
        _dense, sparse = split_vector(point.vector)
        batch_texts.append(text)
        batch_meta.append((point.id, dict(point.payload or {}), sparse))
        if len(batch_meta) >= args.batch:
            flush()
    flush()

    staged = int(client.count(staging, exact=True).count)
    log("")
    log(f"staging {staging}: {staged} point(s) ({migrated} re-embedded, {skipped} skipped)")
    if skipped:
        warn(
            f"{skipped} point(s) were skipped for lack of payload text. They are NOT in "
            f"{staging} and will be dropped by --swap. Re-run without --swap if that is "
            "not acceptable."
        )
    log("")
    log("Next: restart nothing yet — review, then run")
    log(f"  {sys.argv[0]} --swap --yes   (this deletes and replaces {source})")
    return 0


def swap(client: Any, args: argparse.Namespace, src: Dict[str, Any]) -> int:
    from qdrant_client import models as qm

    source, staging = args.collection, args.staging_collection
    if not client.collection_exists(staging):
        die(f"staging collection {staging} does not exist — run --prepare first")

    staged = int(client.count(staging, exact=True).count)
    if staged == 0:
        die(f"staging collection {staging} is empty — refusing to swap")

    # 1. Rollback artifact.
    try:
        snap = client.create_snapshot(collection_name=source)
        log(f"snapshot created: {getattr(snap, 'name', snap)}  (rollback path)")
    except Exception as exc:  # noqa: BLE001
        if not args.allow_no_snapshot:
            die(
                f"could not snapshot {source} ({exc}). Re-run with --allow-no-snapshot "
                "only if you have another backup."
            )
        warn(f"snapshot failed ({exc}) — continuing because --allow-no-snapshot was given")

    # 2. Recreate the source collection with the staging schema.
    staging_info = client.get_collection(staging)
    dense = dense_params(staging_info)
    sparse_cfg = None
    if SPARSE_NAME in sparse_names(staging_info):
        sparse_cfg = {SPARSE_NAME: qm.SparseVectorParams(modifier=qm.Modifier.IDF)}

    client.delete_collection(source)
    log(f"deleted {source}")
    client.create_collection(
        collection_name=source,
        vectors_config=qm.VectorParams(
            size=int(dense.size),
            distance=getattr(dense, "distance", qm.Distance.COSINE),
            on_disk=bool(getattr(dense, "on_disk", False)),
        ),
        sparse_vectors_config=sparse_cfg,
    )
    log(f"recreated {source} ({int(dense.size)}-dim)")

    # 3. Point-copy staging -> source (no re-embedding).
    copied = 0
    out: List[Any] = []
    for point in scroll_all(client, staging, with_vectors=True):
        out.append(qm.PointStruct(id=point.id, vector=point.vector, payload=point.payload or {}))
        if len(out) >= 128:
            client.upsert(collection_name=source, points=out, wait=True)
            copied += len(out)
            out = []
    if out:
        client.upsert(collection_name=source, points=out, wait=True)
        copied += len(out)
    log(f"copied {copied} point(s) into {source}")

    # 4. Verify, then drop staging.
    final = int(client.count(source, exact=True).count)
    if final != staged:
        die(
            f"count mismatch after swap: {source} has {final}, staging had {staged}. "
            f"{staging} was left in place; the snapshot above is the rollback path."
        )
    client.delete_collection(staging)
    log(f"dropped {staging}")
    log("")
    log(f"DONE: {source} is now {int(dense.size)}-dim with {final} point(s).")
    log("Restart the gateway/WebUI so mem0_oss re-reads the collection.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Re-embed a mem0_oss Qdrant collection into a new dimension.")
    ap.add_argument("--qdrant-url", default=os.environ.get("MEM0_OSS_QDRANT_URL") or DEFAULT_QDRANT_URL)
    ap.add_argument("--collection", default=os.environ.get("MEM0_OSS_COLLECTION") or DEFAULT_COLLECTION)
    ap.add_argument("--embed-url", default=DEFAULT_EMBED_URL)
    ap.add_argument("--embed-model", default=DEFAULT_EMBED_MODEL)
    ap.add_argument("--target-dims", type=int, default=DEFAULT_TARGET_DIMS)
    ap.add_argument("--staging-collection", default=None,
                    help="defaults to <collection>__vulpy<dims>")
    ap.add_argument("--batch", type=int, default=DEFAULT_BATCH)
    ap.add_argument("--prepare", action="store_true", help="build the re-embedded staging collection")
    ap.add_argument("--swap", action="store_true", help="replace the source with the staging collection")
    ap.add_argument("--yes", action="store_true", help="required with --swap")
    ap.add_argument("--allow-no-snapshot", action="store_true",
                    help="proceed with --swap even if the rollback snapshot could not be created")
    args = ap.parse_args()

    if args.prepare and args.swap:
        die("choose one of --prepare or --swap")
    args.staging_collection = args.staging_collection or f"{args.collection}__vulpy{args.target_dims}"

    client = connect(args.qdrant_url)
    src = report(client, args.collection, args.target_dims)

    if args.swap:
        if not args.yes:
            die("--swap deletes and replaces the source collection; re-run with --yes")
        return swap(client, args, src)
    if args.prepare:
        return prepare(client, args, src)

    log("")
    log("dry run — nothing changed. Next: --prepare, then --swap --yes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
