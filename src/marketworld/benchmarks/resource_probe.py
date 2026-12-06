"""Fail-closed Linux memory availability probe for benchmark safety gates."""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath


class _CgroupFileProbeError(Exception):
    def __init__(self, state: str, level: int, field: str) -> None:
        super().__init__(state)
        self.state = state
        self.level = level
        self.field = field


def _mount_unescape(value: str) -> str:
    return re.sub(
        r"\\([0-7]{3})",
        lambda match: chr(int(match.group(1), 8)),
        value,
    )


def _memory_memberships(cgroup_text: str) -> list[tuple[str, str]]:
    memberships: list[tuple[str, str]] = []
    for line in cgroup_text.splitlines():
        hierarchy, separator, remainder = line.partition(":")
        if not separator:
            raise ValueError("malformed cgroup membership")
        controllers, separator, member_path = remainder.partition(":")
        if not separator or not member_path.startswith("/"):
            raise ValueError("malformed cgroup membership path")
        controller_names = set(controllers.split(",")) if controllers else set()
        if hierarchy == "0" and not controllers:
            memberships.append(("v2", member_path))
        elif "memory" in controller_names:
            memberships.append(("v1", member_path))
    return memberships


def _memory_mounts(mountinfo_text: str) -> list[tuple[str, str, str]]:
    mounts: list[tuple[str, str, str]] = []
    for line in mountinfo_text.splitlines():
        fields = line.split()
        try:
            separator = fields.index("-")
            filesystem = fields[separator + 1]
            mount_root = _mount_unescape(fields[3])
            mount_point = _mount_unescape(fields[4])
            source = fields[separator + 2]
            super_options = fields[separator + 3].split(",")
        except (ValueError, IndexError):
            raise ValueError("malformed mountinfo entry") from None
        if filesystem == "cgroup2":
            mounts.append(("v2", mount_root, mount_point))
        elif filesystem == "cgroup" and (
            source == "memory" or "memory" in super_options
        ):
            mounts.append(("v1", mount_root, mount_point))
    return mounts


def _path_is_below(path: PurePosixPath, root: PurePosixPath) -> bool:
    return path == root or root in path.parents


def _available_for_mount(
    *, version: str, member: str, mount_root: str, mount_point: str,
    filesystem_root: Path,
) -> int:
    member_path = PurePosixPath(member)
    hierarchy_root = PurePosixPath(mount_root)
    if hierarchy_root != PurePosixPath("/"):
        raise ValueError("cgroup mount hides limits above its non-root mount root")
    if not _path_is_below(member_path, hierarchy_root):
        raise ValueError("membership is outside cgroup mount root")
    relative = member_path.relative_to(hierarchy_root)
    mount_directory = filesystem_root / mount_point.lstrip("/")
    group_directory = mount_directory.joinpath(*relative.parts)
    limit_name, usage_name = (
        ("memory.max", "memory.current")
        if version == "v2" else
        ("memory.limit_in_bytes", "memory.usage_in_bytes")
    )

    candidates: list[int] = []
    directory = group_directory
    level = 0
    while True:
        try:
            raw_limit = (directory / limit_name).read_text(encoding="ascii").strip()
        except FileNotFoundError as exc:
            raise _CgroupFileProbeError("missing", level, "limit") from exc
        except OSError as exc:
            raise _CgroupFileProbeError("unreadable", level, "limit") from exc
        try:
            raw_usage = (directory / usage_name).read_text(encoding="ascii").strip()
        except FileNotFoundError as exc:
            raise _CgroupFileProbeError("missing", level, "current") from exc
        except OSError as exc:
            raise _CgroupFileProbeError("unreadable", level, "current") from exc
        try:
            usage = int(raw_usage)
        except ValueError as exc:
            raise _CgroupFileProbeError("parse_invalid", level, "current") from exc
        if raw_limit != "max":
            try:
                limit = int(raw_limit)
            except ValueError as exc:
                raise _CgroupFileProbeError("parse_invalid", level, "limit") from exc
            if 0 < limit < (1 << 60):
                candidates.append(max(0, limit - usage))
        if directory == mount_directory:
            break
        if mount_directory not in directory.parents:
            raise ValueError("cgroup path escaped its mounted hierarchy")
        directory = directory.parent
        level += 1
    return min(candidates) if candidates else (1 << 63) - 1


def _v2_memory_controller_state(
    mount_directory: Path, group_directory: Path,
) -> tuple[str, int | None]:
    """Report whether memory is available and enabled along a v2 path."""
    try:
        available = (mount_directory / "cgroup.controllers").read_text(
            encoding="ascii"
        ).split()
    except OSError:
        return "unknown", None
    if "memory" not in available:
        return "unavailable", 0

    parents: list[Path] = []
    directory = group_directory.parent
    while True:
        parents.append(directory)
        if directory == mount_directory:
            break
        if mount_directory not in directory.parents:
            return "unknown", None
        directory = directory.parent
    for level, parent in enumerate(reversed(parents)):
        try:
            enabled = (parent / "cgroup.subtree_control").read_text(
                encoding="ascii"
            ).split()
        except OSError:
            return "unknown", level
        if "memory" not in enabled:
            return "disabled", level
    return "enabled", None


def linux_memory_bytes(
    proc_root: Path = Path("/proc"), filesystem_root: Path = Path("/"),
    diagnostics: dict[str, object] | None = None,
) -> tuple[int | None, int | None]:
    """Return host total and available bytes, bounded by every cgroup ancestor.

    The cgroup limit is considered confirmed only when the process membership,
    matching mount, and every ancestor's limit and usage files can be read.
    """
    if diagnostics is not None:
        diagnostics.clear()

    def record_probe(reason: str, **details: object) -> None:
        if diagnostics is not None:
            diagnostics.update({"status": reason, **details})

    try:
        meminfo: dict[str, int] = {}
        for line in (proc_root / "meminfo").read_text(encoding="ascii").splitlines():
            key, separator, value = line.partition(":")
            if separator and key in {"MemTotal", "MemAvailable"}:
                meminfo[key] = int(value.split()[0]) * 1024
        total = meminfo.get("MemTotal")
        host_available = meminfo.get("MemAvailable")
        if total is None or host_available is None:
            record_probe("host_meminfo_incomplete")
            return total, None
        memberships = _memory_memberships(
            (proc_root / "self/cgroup").read_text(encoding="ascii")
        )
        mounts = _memory_mounts(
            (proc_root / "self/mountinfo").read_text(encoding="ascii")
        )
    except (OSError, ValueError, IndexError):
        record_probe("cgroup_metadata_unreadable")
        return None, None

    if not memberships:
        record_probe("cgroup_membership_missing")
        return total, None
    if diagnostics is not None:
        diagnostics.update({
            "membership_modes": sorted({mode for mode, _ in memberships}),
            "membership_depths": sorted({
                len(PurePosixPath(member).parts) - 1 for _, member in memberships
            }),
            "mounts": [
                {
                    "mode": mode,
                    "root_is_hierarchy_root": mount_root == "/",
                    "mount_point_is_root": mount_point == "/",
                }
                for mode, mount_root, mount_point in mounts
            ],
        })
    available_candidates = [host_available]
    for version, member in memberships:
        member_path = PurePosixPath(member)
        matching = [
            mount for mount in mounts
            if mount[0] == version
            and _path_is_below(member_path, PurePosixPath(mount[1]))
        ]
        if not matching:
            record_probe("matching_memory_mount_missing")
            return total, None
        for _, mount_root, mount_point in matching:
            if PurePosixPath(mount_root) != PurePosixPath("/"):
                record_probe("mount_hides_ancestor_limits")
                return total, None
            if version == "v2":
                state, level = _v2_memory_controller_state(
                    filesystem_root / mount_point.lstrip("/"),
                    filesystem_root / mount_point.lstrip("/")
                    / PurePosixPath(member).relative_to(PurePosixPath(mount_root)),
                )
                if diagnostics is not None:
                    diagnostics["memory_controller_state"] = state
                    if level is not None:
                        diagnostics["memory_controller_level"] = level
                if state != "enabled":
                    record_probe(
                        "v2_memory_controller_not_confirmed",
                        memory_controller_state=state,
                    )
                    return total, None
            try:
                available_candidates.append(_available_for_mount(
                    version=version, member=member, mount_root=mount_root,
                    mount_point=mount_point, filesystem_root=filesystem_root,
                ))
            except _CgroupFileProbeError as exc:
                record_probe(
                    "ancestor_file_probe_failed", file_state=exc.state,
                    ancestor_level=exc.level, file_kind=exc.field,
                )
                return total, None
            except (OSError, ValueError, IndexError):
                record_probe("ancestor_limit_or_usage_incomplete")
                return total, None
    record_probe("confirmed", cgroup_constraints_checked=True)
    return total, min(available_candidates)
