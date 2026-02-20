"""
Docker Volume Manager MCP Server
---------------------------------
A FastMCP 2.0 server that exposes tools for inspecting and cleaning up
Docker volumes. Designed to be used by two specialized agents:

  - Inspector Agent  →  read-only tools (list, inspect, cross-reference)
  - Cleanup Agent    →  write tools (delete_volume, delete_volumes_batch)

Run with:
    uv run fastmcp dev server.py
    # or
    python server.py
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import docker
import docker.errors
from fastmcp import FastMCP
from pydantic import BaseModel

# ---------------------------------------------------------------------------
# Server bootstrap
# ---------------------------------------------------------------------------

mcp = FastMCP(
    name="DockerVolumeManager",
    instructions=(
        "You are connected to a Docker Volume Manager. "
        "Use the read tools to analyse volumes before taking any destructive action. "
        "Always prefer dry_run=True first when deleting volumes."
    ),
)

# ---------------------------------------------------------------------------
# Shared Docker client helper
# ---------------------------------------------------------------------------


def _client() -> docker.DockerClient:
    """Return a Docker client connected to the local daemon."""
    try:
        return docker.from_env()
    except docker.errors.DockerException as exc:
        raise RuntimeError(
            f"Cannot connect to Docker daemon. Is Docker running? Details: {exc}"
        ) from exc


# ---------------------------------------------------------------------------
# Pydantic return models  (gives the agent clean, typed JSON)
# ---------------------------------------------------------------------------


class VolumeInfo(BaseModel):
    name: str
    driver: str
    mountpoint: str
    created_at: str | None
    labels: dict[str, str]
    scope: str
    size_bytes: int | None  # only populated by get_disk_usage


class ContainerInfo(BaseModel):
    id: str
    name: str
    status: str           # running | exited | paused | …
    image: str            # first tag, or short_id if untagged
    mounted_volumes: list[str]


class StaleCandidate(BaseModel):
    name: str
    created_at: str | None
    size_bytes: int | None
    reason: str          # human-readable explanation
    confidence: str      # "high" | "medium" | "low"


class ImageInfo(BaseModel):
    id: str
    short_id: str
    tags: list[str]
    labels: dict[str, str]
    created_at: str | None
    size_bytes: int | None
    architecture: str | None


class DiskUsage(BaseModel):
    volumes_total: int
    volumes_reclaimable: str
    volume_details: list[dict[str, Any]]


class DeletionResult(BaseModel):
    name: str
    deleted: bool
    dry_run: bool
    error: str | None


# ---------------------------------------------------------------------------
# ── READ TOOLS (Inspector Agent) ────────────────────────────────────────────
# ---------------------------------------------------------------------------


@mcp.tool()
def list_volumes() -> list[VolumeInfo]:
    """
    List all Docker volumes on the local machine.

    Returns basic metadata for each volume. Use `inspect_volume` for more
    detail, and `list_containers` to cross-reference which volumes are in use.
    """
    client = _client()
    result: list[VolumeInfo] = []

    for vol in client.volumes.list():
        attrs = vol.attrs or {}
        result.append(
            VolumeInfo(
                name=vol.name,
                driver=attrs.get("Driver", "unknown"),
                mountpoint=attrs.get("Mountpoint", ""),
                created_at=attrs.get("CreatedAt"),
                labels=attrs.get("Labels") or {},
                scope=attrs.get("Scope", "local"),
                size_bytes=None,  # not available from list()
            )
        )

    return result


@mcp.tool()
def inspect_volume(name: str) -> VolumeInfo:
    """
    Return detailed metadata for a single Docker volume.

    Args:
        name: The volume name (as returned by list_volumes).
    """
    client = _client()
    try:
        vol = client.volumes.get(name)
    except docker.errors.NotFound:
        raise ValueError(f"Volume '{name}' not found.")

    attrs = vol.attrs or {}
    return VolumeInfo(
        name=vol.name,
        driver=attrs.get("Driver", "unknown"),
        mountpoint=attrs.get("Mountpoint", ""),
        created_at=attrs.get("CreatedAt"),
        labels=attrs.get("Labels") or {},
        scope=attrs.get("Scope", "local"),
        size_bytes=None,
    )


@mcp.tool()
def get_images() -> list[ImageInfo]:
    """
    List all Docker images on the local machine.

    Useful for cross-referencing volumes with the images that created them,
    and for identifying images belonging to stopped or removed containers.
    """
    client = _client()
    result: list[ImageInfo] = []

    for img in client.images.list(all=True):
        attrs = img.attrs or {}
        result.append(
            ImageInfo(
                id=img.id,
                short_id=img.short_id,
                tags=img.tags or [],          # dangling images have no tags
                labels=img.labels or {},
                created_at=attrs.get("Created"),
                size_bytes=attrs.get("Size"),
                architecture=attrs.get("Architecture"),
            )
        )

    return result


@mcp.tool()
def get_containers(include_stopped: bool = True) -> list[ContainerInfo]:
    """
    List all containers and the volumes each one mounts.

    Args:
        include_stopped: When True (default), includes exited/stopped
                         containers — critical for detecting volumes that
                         are still technically "in use" by a stopped container.
    """
    client = _client()
    result: list[ContainerInfo] = []

    for c in client.containers.list(all=include_stopped):
        attrs = c.attrs or {}
        mounts = attrs.get("Mounts") or []
        volume_names = [
            m["Name"]
            for m in mounts
            if m.get("Type") == "volume" and m.get("Name")
        ]
        # image.tags can be empty for dangling/untagged images — safe fallback
        image_tags = getattr(c, "image", None)
        image_label = (
            image_tags.tags[0] if image_tags and image_tags.tags else c.image.short_id
        )
        result.append(
            ContainerInfo(
                id=c.short_id,
                name=c.name,
                status=c.status,
                image=image_label,
                mounted_volumes=volume_names,
            )
        )

    return result


@mcp.tool()
def get_disk_usage() -> DiskUsage:
    """
    Return a summary of Docker disk usage, including per-volume sizes.

    Equivalent to `docker system df -v`.
    """
    client = _client()
    df = client.df()

    volumes_raw = df.get("Volumes") or []
    volume_details = []
    for v in volumes_raw:
        usage = v.get("UsageData") or {}
        volume_details.append(
            {
                "name": v.get("Name"),
                "driver": v.get("Driver"),
                "size_bytes": usage.get("Size", -1),
                "ref_count": usage.get("RefCount", 0),
            }
        )

    # Build a human-readable reclaimable size (Docker gives it in bytes)
    reclaimable_bytes = sum(
        v["size_bytes"]
        for v in volume_details
        if v["size_bytes"] > 0 and v["ref_count"] == 0
    )
    reclaimable_str = _fmt_bytes(reclaimable_bytes)

    return DiskUsage(
        volumes_total=len(volume_details),
        volumes_reclaimable=reclaimable_str,
        volume_details=volume_details,
    )


@mcp.tool()
def identify_stale_volumes() -> list[StaleCandidate]:
    """
    Analyse all volumes and return candidates for deletion, ranked by
    staleness confidence.

    Staleness heuristics (applied in order of confidence):
      HIGH   – volume has zero container references (dangling), confirmed
               by both the volume list and container mount inspection.
      MEDIUM – volume has no labels and was created more than 7 days ago.
      LOW    – volume name contains common ephemeral patterns
               (e.g. test, tmp, temp, cache, dev, ci).

    Always review this list before calling delete_volume.
    """
    client = _client()

    # --- Collect all volumes ---
    all_volumes = {v.name: v for v in client.volumes.list()}

    # --- Collect all volume names referenced by any container ---
    referenced: set[str] = set()
    for c in client.containers.list(all=True):
        attrs = c.attrs or {}
        for m in attrs.get("Mounts") or []:
            if m.get("Type") == "volume" and m.get("Name"):
                referenced.add(m["Name"])

    # --- Disk usage for sizes ---
    df = client.df()
    size_map: dict[str, int] = {}
    for v in df.get("Volumes") or []:
        usage = v.get("UsageData") or {}
        size_map[v.get("Name", "")] = usage.get("Size", -1)

    now = datetime.now(tz=timezone.utc)
    candidates: list[StaleCandidate] = []

    EPHEMERAL_PATTERNS = ("test", "tmp", "temp", "cache", "dev", "ci", "demo", "debug")

    for name, vol in all_volumes.items():
        attrs = vol.attrs or {}
        created_str: str | None = attrs.get("CreatedAt")
        labels: dict = attrs.get("Labels") or {}
        size = size_map.get(name)

        is_dangling = name not in referenced
        age_days: float | None = None

        if created_str:
            try:
                # Docker timestamps look like: 2024-01-15T10:23:45.123456789Z
                created_dt = datetime.fromisoformat(
                    created_str.replace("Z", "+00:00").split(".")[0] + "+00:00"
                )
                age_days = (now - created_dt).days
            except ValueError:
                pass

        if is_dangling:
            reason = "Not mounted by any container (running or stopped)."
            if age_days is not None:
                reason += f" Created {age_days} day(s) ago."
            candidates.append(
                StaleCandidate(
                    name=name,
                    created_at=created_str,
                    size_bytes=size,
                    reason=reason,
                    confidence="high",
                )
            )
        elif not labels and age_days is not None and age_days > 7:
            candidates.append(
                StaleCandidate(
                    name=name,
                    created_at=created_str,
                    size_bytes=size,
                    reason=(
                        f"No labels attached and created {age_days} day(s) ago. "
                        "May be leftover from a previous project."
                    ),
                    confidence="medium",
                )
            )
        elif any(pat in name.lower() for pat in EPHEMERAL_PATTERNS):
            candidates.append(
                StaleCandidate(
                    name=name,
                    created_at=created_str,
                    size_bytes=size,
                    reason=(
                        f"Volume name contains an ephemeral pattern "
                        f"({', '.join(p for p in EPHEMERAL_PATTERNS if p in name.lower())})."
                    ),
                    confidence="low",
                )
            )

    # Sort: high → medium → low, then by size descending
    order = {"high": 0, "medium": 1, "low": 2}
    candidates.sort(
        key=lambda c: (order[c.confidence], -(c.size_bytes or 0))
    )

    return candidates


# ---------------------------------------------------------------------------
# ── WRITE TOOLS (Cleanup Agent) ─────────────────────────────────────────────
# ---------------------------------------------------------------------------


@mcp.tool()
def delete_volume(name: str, dry_run: bool = True) -> DeletionResult:
    """
    Delete a single Docker volume.

    Args:
        name:    The exact volume name to remove.
        dry_run: When True (default), only simulate — no data is deleted.
                 Set to False to permanently remove the volume.

    Safety: Will refuse to delete a volume that is currently mounted by
    any container (running or stopped) unless you force-remove it via the
    Docker CLI directly.
    """
    if dry_run:
        return DeletionResult(name=name, deleted=False, dry_run=True, error=None)

    client = _client()
    try:
        vol = client.volumes.get(name)
        vol.remove(force=False)
        return DeletionResult(name=name, deleted=True, dry_run=False, error=None)
    except docker.errors.NotFound:
        return DeletionResult(
            name=name, deleted=False, dry_run=False,
            error="Volume not found — may have already been deleted."
        )
    except docker.errors.APIError as exc:
        return DeletionResult(
            name=name, deleted=False, dry_run=False,
            error=f"Docker API error: {exc.explanation}"
        )


@mcp.tool()
def delete_volumes_batch(
    names: list[str], dry_run: bool = True
) -> list[DeletionResult]:
    """
    Delete multiple Docker volumes in one call.

    Args:
        names:   List of volume names to remove.
        dry_run: When True (default), simulate only. Set to False to
                 permanently remove all listed volumes.

    Returns a per-volume result so partial failures are visible.
    """
    results: list[DeletionResult] = []
    for name in names:
        results.append(delete_volume(name=name, dry_run=dry_run))
    return results


# ---------------------------------------------------------------------------
# ── UTILITY ─────────────────────────────────────────────────────────────────
# ---------------------------------------------------------------------------


def _fmt_bytes(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n //= 1024
    return f"{n:.1f} PB"


# ---------------------------------------------------------------------------
# Entry-point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # STDIO transport — works out of the box with Claude Desktop, ADK, etc.
    mcp.run()
