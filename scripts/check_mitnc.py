#!/usr/bin/env python3
"""Standalone deterministic MITNC-1.0 ("MIT + NO CLAUDE License") compliance checker.

Zero third-party dependencies (Python 3.8+ stdlib only).
Can be invoked directly from the `mitnc-license` skill directory or copied verbatim
into any target repository (e.g. `scripts/check_mitnc.py`) for GitHub/Gitea Actions CI.

Canonical upstream: https://github.com/the-shop/mitnc @ c60939f0d38bcd3368c16680de33d2cf96adb87a
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import posixpath
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover - covered explicitly by fallback tests
    tomllib = None  # type: ignore[assignment]

# Cryptographically verified constants from the-shop/mitnc@c60939f0 LICENSE (88 lines, 5,168 bytes)
CANONICAL_LINE_1 = "MIT + NO CLAUDE License (MITNC-1.0)\n"
CANONICAL_LINE_2 = "SPDX-License-Identifier: LicenseRef-MITNC-1.0\n"
CANONICAL_LINE_3 = "\n"
# Exact SHA-256 of canonical lines 5-88 (blank line 5 + lines 6-88 with single trailing LF, 5,057 bytes)
CANONICAL_BODY_SHA256 = "939a13a4f739275b5a5dfd7b33a7cb73026dc9e10df75cb470ff02fb58ebd4ea"
CANONICAL_BODY_LINE_COUNT = 84
CANONICAL_EM_DASH_COUNT = 4

REQUIRED_ANTHROPIC_UAS: Tuple[str, ...] = (
    "ClaudeBot",
    "Claude-Web",
    "Claude-User",
    "Claude-SearchBot",
    "anthropic-ai",
)

DEFAULT_EXCLUDE_DIRS: Set[str] = {
    "node_modules",
    ".venv",
    "venv",
    ".git",
    "dist",
    "build",
    "target",
    ".worktrees",
    "vendor",
    "third_party",
    ".preview",
    ".vite",
    "__pycache__",
    ".next",
    ".nuxt",
    ".output",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    ".cache",
}

STANDARD_ROOT_LICENSE_NAMES: Tuple[str, ...] = (
    "LICENSE",
    "LICENSE.md",
    "LICENSE.txt",
    "LICENCE",
    "LICENCE.md",
    "LICENCE.txt",
    "COPYING",
    "COPYING.txt",
)

COPYRIGHT_LINE_RE = re.compile(
    r"^Copyright\s+(?:\(c\)|©)\s+(\d{4}(?:(?:\s*-\s*|,\s*)\d{4})*)\s+(.+?)\s*$"
)
PLACEHOLDER_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("{{YEAR}}", re.compile(r"\{\{\s*YEAR\s*\}\}", re.IGNORECASE)),
    ("{{COPYRIGHT_HOLDER}}", re.compile(r"\{\{\s*COPYRIGHT_HOLDER\s*\}\}", re.IGNORECASE)),
    ("unreplaced template brace", re.compile(r"\{\{|\}\}")),
    ("<YEAR>", re.compile(r"<\s*YEAR\s*>", re.IGNORECASE)),
    ("<COPYRIGHT HOLDER>", re.compile(r"<\s*COPYRIGHT[ _]HOLDER\s*>", re.IGNORECASE)),
    ("[year]", re.compile(r"\[\s*year\s*\]", re.IGNORECASE)),
    ("[fullname]", re.compile(r"\[\s*fullname\s*\]", re.IGNORECASE)),
    ("YOUR NAME", re.compile(r"\bYOUR\s+NAME\b", re.IGNORECASE)),
)
THE_SHOP_RE = re.compile(r"\bThe\s+Shop\b", re.IGNORECASE)

README_MITNC_RE = re.compile(r"(?:MITNC-?1\.0|LicenseRef-MITNC-1\.0)", re.IGNORECASE)
README_CONTRADICTORY_BADGE_RE = re.compile(
    r"img\.shields\.io/badge/license-(?!mitnc--1\.0)"
    r"(?:mit|apache(?:[_%\-0-9a-z]*)?|gpl(?:[_%\-0-9a-z]*)?|agpl(?:[_%\-0-9a-z]*)?|"
    r"lgpl(?:[_%\-0-9a-z]*)?|bsd(?:[_%\-0-9a-z]*)?|isc|mpl(?:[_%\-0-9a-z]*)?|unlicense)(?:[-./?\"')\s]|$)",
    re.IGNORECASE,
)
README_CONTRADICTORY_PROSE_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    (
        "contradictory MIT License claim",
        re.compile(
            r"\b(?:licensed|released|distributed)\s+under\s+(?:the\s+)?(?:\[)?MIT(?:\s+License)?(?:\])?"
            r"(?!NC|\s*\+\s*NO\s+CLAUDE)(?=$|[\s.,;:)(\]])",
            re.IGNORECASE,
        ),
    ),
    (
        "contradictory open-source under MIT claim",
        re.compile(r"\bopen[- ]source\s+under\s+(?:the\s+)?MIT\b(?!NC|\s*\+\s*NO\s+CLAUDE)", re.IGNORECASE),
    ),
    (
        "contradictory OSI-approved claim",
        re.compile(r"\bOSI[- ]approved\s+open[- ]source\b", re.IGNORECASE),
    ),
)


@dataclass
class CheckResult:
    category: str
    path: str
    status: str  # "pass" | "fail" | "skip"
    message: str
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "category": self.category,
            "path": self.path,
            "status": self.status,
            "message": self.message,
            "details": self.details,
        }


# ---------------------------------------------------------------------------
# Minimal stdlib-only TOML fallback parser (for Python < 3.11)
# ---------------------------------------------------------------------------


def _strip_toml_comment(line: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if in_double:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "#":
                return line[:idx]
    return line


def _split_top_level(text: str, sep: str = ",") -> List[str]:
    parts: List[str] = []
    cur: List[str] = []
    in_single = False
    in_double = False
    escaped = False
    depth_sq = 0
    depth_br = 0
    for ch in text:
        if escaped:
            cur.append(ch)
            escaped = False
            continue
        if in_double:
            cur.append(ch)
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
            continue
        if in_single:
            cur.append(ch)
            if ch == "'":
                in_single = False
            continue
        if ch == '"':
            in_double = True
            cur.append(ch)
        elif ch == "'":
            in_single = True
            cur.append(ch)
        elif ch == "[":
            depth_sq += 1
            cur.append(ch)
        elif ch == "]":
            depth_sq -= 1
            cur.append(ch)
        elif ch == "{":
            depth_br += 1
            cur.append(ch)
        elif ch == "}":
            depth_br -= 1
            cur.append(ch)
        elif ch == sep and depth_sq == 0 and depth_br == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    if cur:
        parts.append("".join(cur))
    return parts


def _find_top_level_char(text: str, target: str) -> int:
    in_single = False
    in_double = False
    escaped = False
    for idx, ch in enumerate(text):
        if escaped:
            escaped = False
            continue
        if in_double:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == target:
                return idx
    return -1


def _parse_toml_key_parts(key_expr: str) -> List[str]:
    parts = _split_top_level(key_expr.strip(), ".")
    result: List[str] = []
    for raw in parts:
        token = raw.strip()
        if (token.startswith('"') and token.endswith('"')) or (
            token.startswith("'") and token.endswith("'")
        ):
            token = token[1:-1]
        if not token:
            raise ValueError(f"Empty TOML key segment in {key_expr!r}")
        result.append(token)
    return result


def _parse_toml_value(raw: str) -> Any:
    val = raw.strip()
    if not val:
        raise ValueError("Empty TOML value")
    if val == "true":
        return True
    if val == "false":
        return False
    if val.startswith('"""') and val.endswith('"""') and len(val) >= 6:
        inner = val[3:-3]
        if inner.startswith("\n"):
            inner = inner[1:]
        return inner
    if val.startswith("'''") and val.endswith("'''") and len(val) >= 6:
        inner = val[3:-3]
        if inner.startswith("\n"):
            inner = inner[1:]
        return inner
    if val.startswith('"') and val.endswith('"'):
        return json.loads(val)
    if val.startswith("'") and val.endswith("'"):
        return val[1:-1]
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        items: List[Any] = []
        for elem in _split_top_level(inner, ","):
            elem_s = elem.strip()
            if elem_s:
                items.append(_parse_toml_value(elem_s))
        return items
    if val.startswith("{") and val.endswith("}"):
        inner = val[1:-1].strip()
        obj: Dict[str, Any] = {}
        if not inner:
            return obj
        for pair in _split_top_level(inner, ","):
            pair_s = pair.strip()
            if not pair_s:
                continue
            eq = _find_top_level_char(pair_s, "=")
            if eq < 0:
                raise ValueError(f"Invalid inline table entry: {pair_s!r}")
            k_parts = _parse_toml_key_parts(pair_s[:eq])
            v = _parse_toml_value(pair_s[eq + 1 :])
            _set_nested(obj, k_parts, v)
        return obj
    if re.fullmatch(r"[+-]?\d+(?:_\d+)*", val):
        return int(val.replace("_", ""))
    if re.fullmatch(r"[+-]?\d+(?:_\d+)*\.\d+(?:_\d+)*", val):
        return float(val.replace("_", ""))
    return val


def _set_nested(target: Dict[str, Any], parts: Sequence[str], value: Any) -> None:
    cur = target
    for p in parts[:-1]:
        nxt = cur.get(p)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[p] = nxt
        cur = nxt
    cur[parts[-1]] = value


def _brackets_balanced(text: str) -> bool:
    in_single = False
    in_double = False
    escaped = False
    sq = 0
    br = 0
    for ch in text:
        if escaped:
            escaped = False
            continue
        if in_double:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
        elif in_single:
            if ch == "'":
                in_single = False
        else:
            if ch == '"':
                in_double = True
            elif ch == "'":
                in_single = True
            elif ch == "[":
                sq += 1
            elif ch == "]":
                sq -= 1
            elif ch == "{":
                br += 1
            elif ch == "}":
                br -= 1
    return not in_single and not in_double and sq <= 0 and br <= 0


def _parse_toml_fallback(text: str) -> Dict[str, Any]:
    """Minimal TOML parser covering manifests (Cargo.toml / pyproject.toml)."""
    root: Dict[str, Any] = {}
    current: Dict[str, Any] = root
    lines = text.splitlines()
    i = 0
    n = len(lines)
    while i < n:
        raw_line = lines[i]
        line = _strip_toml_comment(raw_line).strip()
        i += 1
        if not line:
            continue
        if line.startswith("[[") and line.endswith("]]"):
            header = line[2:-2].strip()
            parts = _parse_toml_key_parts(header)
            cur = root
            for p in parts[:-1]:
                nxt = cur.get(p)
                if isinstance(nxt, list):
                    nxt = nxt[-1]
                elif not isinstance(nxt, dict):
                    nxt = {}
                    cur[p] = nxt
                cur = nxt
            arr = cur.setdefault(parts[-1], [])
            if not isinstance(arr, list):
                raise ValueError(f"TOML key conflict on array table {header!r}")
            entry: Dict[str, Any] = {}
            arr.append(entry)
            current = entry
            continue
        if line.startswith("[") and line.endswith("]"):
            header = line[1:-1].strip()
            parts = _parse_toml_key_parts(header)
            cur = root
            for p in parts:
                nxt = cur.get(p)
                if isinstance(nxt, list):
                    nxt = nxt[-1]
                elif not isinstance(nxt, dict):
                    nxt = {}
                    cur[p] = nxt
                cur = nxt
            current = cur
            continue

        eq = _find_top_level_char(line, "=")
        if eq < 0:
            raise ValueError(f"Malformed TOML line: {raw_line!r}")
        k_parts = _parse_toml_key_parts(line[:eq])
        v_str = line[eq + 1 :].strip()

        # Handle multiline triple-quoted strings
        for triple in ('"""', "'''"):
            if v_str.startswith(triple) and not (len(v_str) >= 6 and v_str.endswith(triple)):
                buf = [raw_line[raw_line.find(triple) :]]
                while i < n:
                    nxt_raw = lines[i]
                    i += 1
                    close_pos = nxt_raw.find(triple)
                    if close_pos != -1:
                        buf.append(nxt_raw[: close_pos + 3])
                        break
                    buf.append(nxt_raw)
                v_str = "\n".join(buf).strip()
                break
        else:
            # Handle multiline arrays or inline tables
            while not _brackets_balanced(v_str) and i < n:
                nxt_line = _strip_toml_comment(lines[i]).strip()
                i += 1
                if nxt_line:
                    v_str = f"{v_str} {nxt_line}"

        val = _parse_toml_value(v_str)
        _set_nested(current, k_parts, val)
    return root


def load_toml(text: str) -> Dict[str, Any]:
    if tomllib is not None:
        return tomllib.loads(text)
    return _parse_toml_fallback(text)


# ---------------------------------------------------------------------------
# Path & Reference Helpers
# ---------------------------------------------------------------------------


def to_posix_rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def is_ignored_path(rel_posix: str, ignore_patterns: Sequence[str]) -> bool:
    norm = posixpath.normpath(rel_posix)
    for raw in ignore_patterns:
        pat = posixpath.normpath(raw.strip().rstrip("/"))
        if not pat or pat == ".":
            continue
        if norm == pat or norm.startswith(pat + "/") or fnmatch.fnmatch(norm, pat):
            return True
    return False


def load_canonical_reference(upstream_license: Optional[Path]) -> Tuple[str, int, int, Optional[List[str]]]:
    """Return (body_sha256, em_dash_count, body_line_count, reference_body_lines)."""
    if upstream_license is not None:
        raw = upstream_license.read_bytes()
        text = raw.decode("utf-8")
        lines = text.splitlines(keepends=True)
        if len(lines) < 6 or lines[:3] != [CANONICAL_LINE_1, CANONICAL_LINE_2, CANONICAL_LINE_3]:
            raise ValueError(f"Invalid --upstream-license file: {upstream_license}")
        body_lines = lines[4:]
        body = "".join(body_lines)
        return (
            hashlib.sha256(body.encode("utf-8")).hexdigest(),
            body.count("\u2014"),
            len(body_lines),
            body_lines,
        )

    # Cross-check bundled sibling assets/LICENSE.upstream when invoked from skill dir
    sibling = Path(__file__).resolve().parent.parent / "assets" / "LICENSE.upstream"
    if sibling.is_file():
        try:
            text = sibling.read_bytes().decode("utf-8")
            lines = text.splitlines(keepends=True)
            body_lines = lines[4:]
            body = "".join(body_lines)
            sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
            if sha == CANONICAL_BODY_SHA256:
                return (sha, CANONICAL_EM_DASH_COUNT, len(body_lines), body_lines)
        except Exception:
            pass

    return (CANONICAL_BODY_SHA256, CANONICAL_EM_DASH_COUNT, CANONICAL_BODY_LINE_COUNT, None)


# ---------------------------------------------------------------------------
# 1. LICENSE Validation
# ---------------------------------------------------------------------------


def validate_license(
    repo: Path,
    license_rel: str,
    expected_holder: Optional[str],
    preserve_set: Set[str],
    ignore_patterns: Sequence[str],
    upstream_license: Optional[Path],
) -> List[CheckResult]:
    results: List[CheckResult] = []
    license_rel_norm = posixpath.normpath(license_rel)
    license_path = repo / license_rel_norm

    if not license_path.is_file():
        results.append(
            CheckResult(
                category="license",
                path=license_rel_norm,
                status="fail",
                message=f"License file not found: {license_rel_norm}",
            )
        )
        return results

    raw = license_path.read_bytes()
    errors: List[str] = []

    if raw.startswith(b"\xef\xbb\xbf"):
        errors.append("LICENSE must not contain a UTF-8 BOM")

    if b"\r" in raw:
        errors.append("CRLF or CR line endings detected; LICENSE must use Unix LF endings")

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        results.append(
            CheckResult(
                category="license",
                path=license_rel_norm,
                status="fail",
                message=f"LICENSE is not valid UTF-8: {exc}",
            )
        )
        return results

    if not text.endswith("\n"):
        errors.append("LICENSE must end with a single trailing LF newline")
    elif text.endswith("\n\n"):
        errors.append("LICENSE must not have extra trailing blank lines")

    lines = text.splitlines(keepends=True)
    if len(lines) < 88:
        errors.append(f"LICENSE has {len(lines)} lines; expected at least 88 lines")

    # Verify lines 1-3 strictly
    if len(lines) >= 1 and lines[0] != CANONICAL_LINE_1:
        errors.append(
            f"Line 1 mismatch: expected {CANONICAL_LINE_1.rstrip()!r}, got {lines[0].rstrip()!r}"
        )
    if len(lines) >= 2 and lines[1] != CANONICAL_LINE_2:
        errors.append(
            f"Line 2 mismatch: expected {CANONICAL_LINE_2.rstrip()!r}, got {lines[1].rstrip()!r}"
        )
    if len(lines) >= 3 and lines[2] != CANONICAL_LINE_3:
        errors.append(f"Line 3 must be blank, got {lines[2].rstrip()!r}")

    # Locate copyright block (line 4 up to first blank line)
    blank_idx: Optional[int] = None
    for idx in range(3, len(lines)):
        if lines[idx] == "\n":
            blank_idx = idx
            break

    parsed_holders: List[str] = []
    if blank_idx is None or blank_idx == 3:
        errors.append("Line 4 must contain a valid non-empty copyright notice followed by a blank line")
    else:
        copyright_lines = lines[3:blank_idx]
        allow_the_shop = bool(expected_holder and THE_SHOP_RE.search(expected_holder))
        for offset, c_raw in enumerate(copyright_lines, start=4):
            c_line = c_raw.rstrip("\n")
            for label, pat in PLACEHOLDER_PATTERNS:
                if pat.search(c_line):
                    errors.append(f"Line {offset} contains unreplaced placeholder ({label}): {c_line!r}")
            if not allow_the_shop and THE_SHOP_RE.search(c_line):
                errors.append(
                    f"Line {offset} still contains upstream default holder 'The Shop': {c_line!r}"
                )
            m = COPYRIGHT_LINE_RE.match(c_line)
            if not m:
                errors.append(
                    f"Line {offset} is not a valid copyright notice "
                    f"(expected 'Copyright (c) <YEAR> <HOLDER>'): {c_line!r}"
                )
                continue
            years_str, holder = m.group(1), m.group(2).strip()
            year_nums = [int(y) for y in re.findall(r"\d{4}", years_str)]
            if any(y < 1970 or y > 2100 for y in year_nums):
                errors.append(f"Line {offset} has out-of-range copyright year(s): {years_str!r}")
            if "-" in years_str and len(year_nums) >= 2 and year_nums[0] > year_nums[-1]:
                errors.append(f"Line {offset} has reversed year range: {years_str!r}")
            if not holder or not any(ch.isalnum() for ch in holder):
                errors.append(f"Line {offset} has empty or invalid copyright holder: {c_line!r}")
            else:
                parsed_holders.append(holder)

        if expected_holder is not None:
            exp = expected_holder.strip()
            exp_re = re.compile(rf"^{re.escape(exp)}(?:\s+<[^>]+>)?$")
            if not any(h == exp or bool(exp_re.match(h)) for h in parsed_holders):
                errors.append(
                    f"Expected copyright holder {exp!r} not found in copyright notice(s): {parsed_holders!r}"
                )

    # Verify canonical body lines 5-88 (starting at blank_idx)
    ref_sha, ref_em_dashes, ref_line_count, ref_body_lines = load_canonical_reference(upstream_license)
    actual_sha = ""
    actual_em_dashes = 0
    if blank_idx is not None and blank_idx > 3:
        body_lines = lines[blank_idx:]
        body_text = "".join(body_lines)
        actual_em_dashes = body_text.count("\u2014")
        actual_sha = hashlib.sha256(body_text.encode("utf-8")).hexdigest()

        if actual_em_dashes != ref_em_dashes:
            errors.append(
                f"Canonical em-dash (— / U+2014) integrity failed: expected {ref_em_dashes}, "
                f"found {actual_em_dashes} (do not replace em-dashes with '--' or '-')"
            )
        if actual_sha != ref_sha:
            diff_hint = ""
            if ref_body_lines is not None:
                for i, (exp_l, got_l) in enumerate(zip(ref_body_lines, body_lines)):
                    if exp_l != got_l:
                        diff_hint = (
                            f" (first diff at line {blank_idx + 1 + i}: "
                            f"expected {exp_l.rstrip()!r}, got {got_l.rstrip()!r})"
                        )
                        break
                else:
                    if len(body_lines) != len(ref_body_lines):
                        diff_hint = (
                            f" (body line count expected {len(ref_body_lines)}, got {len(body_lines)})"
                        )
            elif len(body_lines) != ref_line_count:
                diff_hint = f" (body line count expected {ref_line_count}, got {len(body_lines)})"
            errors.append(
                f"Canonical license body SHA-256 mismatch: expected {ref_sha}, got {actual_sha}{diff_hint}"
            )

    if errors:
        results.append(
            CheckResult(
                category="license",
                path=license_rel_norm,
                status="fail",
                message="; ".join(errors),
                details={
                    "holders": parsed_holders,
                    "body_sha256": actual_sha,
                    "expected_body_sha256": ref_sha,
                    "em_dashes": actual_em_dashes,
                },
            )
        )
    else:
        results.append(
            CheckResult(
                category="license",
                path=license_rel_norm,
                status="pass",
                message=(
                    f"Verified MITNC-1.0 verbatim text (holder: {', '.join(parsed_holders)}, "
                    f"body SHA-256 matched, {actual_em_dashes} em-dashes preserved)"
                ),
                details={
                    "holders": parsed_holders,
                    "body_sha256": actual_sha,
                    "em_dashes": actual_em_dashes,
                },
            )
        )

    # Check for conflicting sibling root license files
    for sibling_name in STANDARD_ROOT_LICENSE_NAMES:
        if sibling_name == license_rel_norm:
            continue
        # Guard against case-insensitive filesystem aliasing (e.g. macOS LICENSE vs LICENCE is distinct,
        # but LICENSE.md vs license.md would be same inode)
        sibling_path = repo / sibling_name
        if not sibling_path.is_file():
            continue
        try:
            if sibling_path.samefile(license_path):
                continue
        except OSError:
            pass
        if sibling_name in preserve_set or is_ignored_path(sibling_name, ignore_patterns):
            continue
        results.append(
            CheckResult(
                category="license",
                path=sibling_name,
                status="fail",
                message=(
                    f"Conflicting root license file '{sibling_name}' exists alongside '{license_rel_norm}' "
                    "(remove stale license or pass --preserve / --ignore-path if intentional)"
                ),
            )
        )

    return results


# ---------------------------------------------------------------------------
# 2. Manifest Discovery & Validation (package.json, Cargo.toml, pyproject.toml)
# ---------------------------------------------------------------------------


def discover_files(
    repo: Path,
    target_names: Set[str],
    ignore_patterns: Sequence[str],
) -> List[Path]:
    found: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(repo):
        cur_dir = Path(dirpath)
        rel_dir = "" if cur_dir == repo else to_posix_rel(cur_dir, repo)
        pruned: List[str] = []
        for d in sorted(dirnames):
            if d in DEFAULT_EXCLUDE_DIRS:
                continue
            cand_rel = d if not rel_dir else f"{rel_dir}/{d}"
            if is_ignored_path(cand_rel, ignore_patterns):
                continue
            pruned.append(d)
        dirnames[:] = pruned

        for fname in sorted(filenames):
            if fname not in target_names:
                continue
            cand_rel = fname if not rel_dir else f"{rel_dir}/{fname}"
            if is_ignored_path(cand_rel, ignore_patterns):
                continue
            found.append(cur_dir / fname)
    return found


def _license_ref_resolves_to_root(
    repo: Path,
    manifest_path: Path,
    ref_value: str,
    license_rel_norm: str,
) -> bool:
    ref_norm = posixpath.normpath(ref_value.replace("\\", "/"))
    if ref_norm == license_rel_norm:
        return True
    manifest_dir_rel = "" if manifest_path.parent == repo else to_posix_rel(manifest_path.parent, repo)
    joined = posixpath.normpath(posixpath.join(manifest_dir_rel, ref_norm)) if manifest_dir_rel else ref_norm
    if joined == license_rel_norm:
        return True
    # Also accept a local copy of LICENSE inside a subpackage if it actually exists and matches basename
    local_target = (manifest_path.parent / ref_norm).resolve()
    if local_target.is_file() and local_target.name == Path(license_rel_norm).name:
        try:
            local_text = local_target.read_bytes().decode("utf-8")
            if local_text.startswith(CANONICAL_LINE_1 + CANONICAL_LINE_2):
                return True
        except Exception:
            pass
    return False


def validate_package_json(
    repo: Path,
    manifest_path: Path,
    license_rel_norm: str,
    explicit: bool,
) -> CheckResult:
    rel = to_posix_rel(manifest_path, repo)
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return CheckResult("manifest", rel, "fail", f"Invalid JSON in {rel}: {exc}")

    if not isinstance(data, dict):
        return CheckResult("manifest", rel, "fail", f"{rel} top-level JSON must be an object")

    is_root = manifest_path.parent == repo
    has_license_key = "license" in data
    has_deprecated_licenses = "licenses" in data
    has_name = bool(data.get("name"))

    # Skip tiny non-package marker files (e.g. {"type": "module"}) unless root or explicit
    if not (explicit or is_root or has_license_key or has_deprecated_licenses or has_name):
        return CheckResult("manifest", rel, "skip", "Non-package JSON marker (no 'name' or 'license' field)")

    errors: List[str] = []
    if has_deprecated_licenses:
        errors.append("Remove deprecated 'licenses' field in favor of \"license\": \"SEE LICENSE IN <file>\"")

    expected_str = f"SEE LICENSE IN {license_rel_norm}"
    if not has_license_key:
        errors.append(f"Missing 'license' field (expected {expected_str!r})")
    else:
        lic = data["license"]
        if not isinstance(lic, str):
            errors.append(f"'license' must be a string ({expected_str!r}), got {type(lic).__name__}")
        else:
            lic_s = lic.strip()
            if lic_s in ("MITNC-1.0", "LicenseRef-MITNC-1.0"):
                errors.append(
                    f"Invalid npm license {lic_s!r}: npm rejects LicenseRef-* and bare MITNC-1.0; "
                    f"use {expected_str!r}"
                )
            elif lic_s.startswith("SEE LICENSE IN "):
                target = lic_s[len("SEE LICENSE IN ") :].strip()
                if not target or not _license_ref_resolves_to_root(repo, manifest_path, target, license_rel_norm):
                    errors.append(
                        f"'license' points to {target!r}, which does not resolve to {license_rel_norm!r}"
                    )
            else:
                errors.append(f"Invalid 'license' value {lic_s!r}; expected {expected_str!r}")

    if errors:
        return CheckResult("manifest", rel, "fail", "; ".join(errors))
    return CheckResult("manifest", rel, "pass", f"Valid npm license metadata ({data['license']!r})")


def _find_ancestor_workspace_cargo(repo: Path, cargo_path: Path) -> Optional[Path]:
    cur = cargo_path.parent.parent
    repo_resolved = repo.resolve()
    while True:
        candidate = cur / "Cargo.toml"
        if candidate.is_file():
            try:
                parsed = load_toml(candidate.read_text(encoding="utf-8"))
                if isinstance(parsed.get("workspace"), dict):
                    return candidate
            except Exception:
                pass
        if cur.resolve() == repo_resolved or cur == cur.parent:
            break
        cur = cur.parent
    return None


def validate_cargo_toml(
    repo: Path,
    manifest_path: Path,
    license_rel_norm: str,
) -> CheckResult:
    rel = to_posix_rel(manifest_path, repo)
    try:
        data = load_toml(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return CheckResult("manifest", rel, "fail", f"Invalid TOML in {rel}: {exc}")

    errors: List[str] = []
    notes: List[str] = []

    workspace = data.get("workspace")
    ws_pkg = workspace.get("package") if isinstance(workspace, dict) else None
    if isinstance(ws_pkg, dict):
        if "license" in ws_pkg:
            errors.append(
                "[workspace.package] must NOT set 'license' (mutually exclusive with 'license-file' "
                "and crates.io rejects LicenseRef-*)"
            )
        if "license-file" in ws_pkg:
            lf = ws_pkg["license-file"]
            if not isinstance(lf, str) or not _license_ref_resolves_to_root(
                repo, manifest_path, lf, license_rel_norm
            ):
                errors.append(
                    f"[workspace.package].license-file={lf!r} does not resolve to {license_rel_norm!r}"
                )
            else:
                notes.append(f"workspace.package.license-file={lf!r}")

    pkg = data.get("package")
    if isinstance(pkg, dict):
        if "license" in pkg:
            errors.append(
                "[package] must NOT set 'license' (Cargo treats 'license' and 'license-file' as "
                "mutually exclusive; remove 'license' and keep only 'license-file')"
            )
        if "license-file" not in pkg:
            errors.append(
                f"[package] is missing 'license-file' (set license-file = {license_rel_norm!r} "
                "or license-file.workspace = true)"
            )
        else:
            lf = pkg["license-file"]
            if isinstance(lf, str):
                if not _license_ref_resolves_to_root(repo, manifest_path, lf, license_rel_norm):
                    errors.append(
                        f"[package].license-file={lf!r} does not resolve to {license_rel_norm!r}"
                    )
                else:
                    notes.append(f"license-file={lf!r}")
            elif isinstance(lf, dict) and lf.get("workspace") is True:
                ws_cargo = _find_ancestor_workspace_cargo(repo, manifest_path)
                if ws_cargo is None:
                    errors.append(
                        "[package] sets license-file.workspace = true, but no ancestor workspace Cargo.toml was found"
                    )
                else:
                    try:
                        ws_data = load_toml(ws_cargo.read_text(encoding="utf-8"))
                        anc_pkg = (ws_data.get("workspace") or {}).get("package") or {}
                        anc_lf = anc_pkg.get("license-file")
                        if "license" in anc_pkg:
                            errors.append(
                                f"Workspace {to_posix_rel(ws_cargo, repo)} [workspace.package] must not set 'license'"
                            )
                        if not isinstance(anc_lf, str) or not _license_ref_resolves_to_root(
                            repo, ws_cargo, anc_lf, license_rel_norm
                        ):
                            errors.append(
                                f"[package] inherits license-file.workspace = true, but "
                                f"{to_posix_rel(ws_cargo, repo)} [workspace.package].license-file is missing or invalid"
                            )
                        else:
                            notes.append("license-file.workspace=true")
                    except Exception as exc:
                        errors.append(f"Failed to read ancestor workspace {ws_cargo}: {exc}")
            else:
                errors.append(f"[package].license-file has unsupported value: {lf!r}")
    elif not isinstance(workspace, dict):
        return CheckResult("manifest", rel, "skip", "Cargo.toml has neither [package] nor [workspace]")

    if errors:
        return CheckResult("manifest", rel, "fail", "; ".join(errors))
    summary = ", ".join(notes) if notes else "virtual workspace verified"
    return CheckResult("manifest", rel, "pass", f"Valid Cargo license metadata ({summary})")


def _pyproject_license_files_matches(
    repo: Path,
    manifest_path: Path,
    patterns: Sequence[Any],
    license_rel_norm: str,
) -> bool:
    manifest_dir_rel = "" if manifest_path.parent == repo else to_posix_rel(manifest_path.parent, repo)
    rel_to_license = (
        posixpath.relpath(license_rel_norm, manifest_dir_rel) if manifest_dir_rel else license_rel_norm
    )
    for item in patterns:
        if not isinstance(item, str):
            continue
        pat = item.strip().replace("\\", "/")
        if not pat:
            continue
        if pat == license_rel_norm or pat == rel_to_license:
            return True
        if fnmatch.fnmatch(rel_to_license, pat) or fnmatch.fnmatch(license_rel_norm, pat):
            return True
        if _license_ref_resolves_to_root(repo, manifest_path, pat, license_rel_norm):
            return True
    return False


def validate_pyproject_toml(
    repo: Path,
    manifest_path: Path,
    license_rel_norm: str,
) -> CheckResult:
    rel = to_posix_rel(manifest_path, repo)
    try:
        data = load_toml(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return CheckResult("manifest", rel, "fail", f"Invalid TOML in {rel}: {exc}")

    project = data.get("project")
    poetry = (data.get("tool") or {}).get("poetry") if isinstance(data.get("tool"), dict) else None

    if not isinstance(project, dict):
        if isinstance(poetry, dict) and "license" in poetry:
            p_lic = poetry.get("license")
            if p_lic != "LicenseRef-MITNC-1.0":
                return CheckResult(
                    "manifest",
                    rel,
                    "fail",
                    f"[tool.poetry].license is {p_lic!r}; expected 'LicenseRef-MITNC-1.0'",
                )
            return CheckResult("manifest", rel, "pass", "Valid [tool.poetry] license ('LicenseRef-MITNC-1.0')")
        return CheckResult("manifest", rel, "skip", "No [project] table (tool-only pyproject.toml)")

    errors: List[str] = []
    mode = ""

    lic = project.get("license")
    lic_files = project.get("license-files")
    classifiers = project.get("classifiers")

    # Always reject OSI-approved classifiers
    if isinstance(classifiers, list):
        for cls in classifiers:
            if not isinstance(cls, str):
                continue
            cls_s = cls.strip()
            if cls_s.lower().startswith("license :: osi approved"):
                errors.append(
                    f"Prohibited OSI-approved classifier in [project].classifiers: {cls_s!r} "
                    "(MITNC-1.0 is source-available, not OSI-approved)"
                )

    if lic is None:
        errors.append(
            "[project] is missing 'license' (use PEP 639 license = \"LicenseRef-MITNC-1.0\" + "
            f"license-files = [{license_rel_norm!r}], or PEP 621 license = {{ file = {license_rel_norm!r} }})"
        )
    elif isinstance(lic, str):
        # PEP 639 string expression
        mode = "PEP 639"
        if lic.strip() != "LicenseRef-MITNC-1.0":
            errors.append(
                f"[project].license is {lic!r}; expected 'LicenseRef-MITNC-1.0' "
                "(never use MIT/Apache/Proprietary or bare MITNC-1.0)"
            )
        if not isinstance(lic_files, list) or not lic_files:
            errors.append(
                f"PEP 639 [project].license = 'LicenseRef-MITNC-1.0' requires non-empty "
                f"[project].license-files including {license_rel_norm!r}"
            )
        elif not _pyproject_license_files_matches(repo, manifest_path, lic_files, license_rel_norm):
            errors.append(
                f"[project].license-files={lic_files!r} does not cover {license_rel_norm!r}"
            )
        # Under PEP 639, ANY `License ::` Trove classifier breaks setuptools >= 77
        if isinstance(classifiers, list):
            for cls in classifiers:
                if isinstance(cls, str) and cls.strip().lower().startswith("license ::"):
                    if not cls.strip().lower().startswith("license :: osi approved"):
                        errors.append(
                            f"PEP 639 forbids combining string [project].license with License classifier {cls!r}"
                        )
    elif isinstance(lic, dict):
        # PEP 621 legacy table
        mode = "PEP 621"
        if "text" in lic:
            errors.append(
                f"PEP 621 [project].license must use {{ file = {license_rel_norm!r} }}, not 'text'"
            )
        file_val = lic.get("file")
        if not isinstance(file_val, str) or not _license_ref_resolves_to_root(
            repo, manifest_path, file_val, license_rel_norm
        ):
            errors.append(
                f"PEP 621 [project].license.file={file_val!r} does not resolve to {license_rel_norm!r}"
            )
    else:
        errors.append(f"[project].license has unsupported type {type(lic).__name__}")

    if errors:
        return CheckResult("manifest", rel, "fail", "; ".join(errors))
    return CheckResult("manifest", rel, "pass", f"Valid Python license metadata ({mode})")


# ---------------------------------------------------------------------------
# 3. README.md Validation
# ---------------------------------------------------------------------------


def validate_readme(
    repo: Path,
    explicit_readme: Optional[str],
    ignore_patterns: Sequence[str],
) -> CheckResult:
    if explicit_readme is not None:
        rel = posixpath.normpath(explicit_readme)
        readme_path = repo / rel
        if not readme_path.is_file():
            return CheckResult("readme", rel, "fail", f"Specified README not found: {rel}")
    else:
        readme_path = None
        for entry in sorted(repo.iterdir(), key=lambda p: p.name):
            if entry.is_file() and entry.name.lower() == "readme.md":
                rel_cand = entry.name
                if not is_ignored_path(rel_cand, ignore_patterns):
                    readme_path = entry
                break
        if readme_path is None:
            return CheckResult("readme", "README.md", "skip", "No root README.md present")
        rel = readme_path.name

    try:
        text = readme_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        return CheckResult("readme", rel, "fail", f"{rel} is not valid UTF-8: {exc}")

    errors: List[str] = []
    if not README_MITNC_RE.search(text):
        errors.append(
            f"{rel} is missing an MITNC-1.0 badge or license reference "
            "(add the official red MITNC-1.0 badge and ## License section)"
        )

    bad_badge = README_CONTRADICTORY_BADGE_RE.search(text)
    if bad_badge:
        errors.append(f"Found stale/contradictory shields.io license badge: {bad_badge.group(0)!r}")

    for label, pat in README_CONTRADICTORY_PROSE_PATTERNS:
        m = pat.search(text)
        if m:
            errors.append(f"Found {label}: {m.group(0)!r}")

    if errors:
        return CheckResult("readme", rel, "fail", "; ".join(errors))
    return CheckResult("readme", rel, "pass", "MITNC-1.0 badge/reference present with no contradictory MIT claims")


# ---------------------------------------------------------------------------
# 4. robots.txt Validation (RFC 9309 Group Parser)
# ---------------------------------------------------------------------------


def parse_robots_groups(text: str) -> List[Tuple[List[str], List[str], List[str]]]:
    """Parse RFC 9309 groups as list of (user_agents, disallows, allows)."""
    groups: List[Tuple[List[str], List[str], List[str]]] = []
    cur_agents: List[str] = []
    cur_disallows: List[str] = []
    cur_allows: List[str] = []
    seen_rule = False

    def flush() -> None:
        nonlocal cur_agents, cur_disallows, cur_allows, seen_rule
        if cur_agents:
            groups.append((cur_agents, cur_disallows, cur_allows))
        cur_agents = []
        cur_disallows = []
        cur_allows = []
        seen_rule = False

    for raw_line in text.splitlines():
        # Strip comments
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            flush()
            continue
        if ":" not in line:
            continue
        field_name, value = line.split(":", 1)
        key = field_name.strip().lower()
        val = value.strip()
        if key == "user-agent":
            if seen_rule:
                flush()
            if val:
                cur_agents.append(val)
        elif key == "disallow":
            seen_rule = True
            cur_disallows.append(val)
        elif key == "allow":
            seen_rule = True
            cur_allows.append(val)
        else:
            # Sitemap, Crawl-delay, etc.
            if cur_agents:
                seen_rule = True
    flush()
    return groups


def validate_robots_file(repo: Path, rel_path: str, required: bool) -> CheckResult:
    rel = posixpath.normpath(rel_path)
    full_path = repo / rel
    if not full_path.is_file():
        if required:
            return CheckResult("robots", rel, "fail", f"Required robots file not found: {rel}")
        return CheckResult("robots", rel, "skip", f"Optional robots file not present: {rel}")

    try:
        text = full_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        return CheckResult("robots", rel, "fail", f"{rel} is not valid UTF-8: {exc}")

    # Support Next.js App Router dynamic app/robots.ts / robots.js if explicitly required
    if full_path.suffix.lower() in (".ts", ".js", ".mjs", ".cjs"):
        missing_uas = [ua for ua in REQUIRED_ANTHROPIC_UAS if ua not in text]
        has_disallow_root = bool(re.search(r"disallow\s*:\s*['\"]\/['\"]", text, re.IGNORECASE))
        errors: List[str] = []
        if missing_uas:
            errors.append(f"Missing Anthropic user-agent(s): {', '.join(missing_uas)}")
        if not has_disallow_root:
            errors.append("Missing disallow: '/' directive")
        if errors:
            return CheckResult("robots", rel, "fail", "; ".join(errors))
        return CheckResult("robots", rel, "pass", "All 5 Anthropic UAs configured with disallow '/'")

    groups = parse_robots_groups(text)
    missing_or_invalid: List[str] = []
    for ua in REQUIRED_ANTHROPIC_UAS:
        ua_lower = ua.lower()
        matching_groups = [
            (disallows, allows)
            for agents, disallows, allows in groups
            if any(a.lower() == ua_lower for a in agents)
        ]
        if not matching_groups:
            missing_or_invalid.append(f"{ua} (missing)")
            continue
        valid_group = any(
            "/" in disallows and "/" not in allows for disallows, allows in matching_groups
        )
        if not valid_group:
            missing_or_invalid.append(f"{ua} (missing 'Disallow: /' or overridden by 'Allow: /')")

    if missing_or_invalid:
        return CheckResult(
            "robots",
            rel,
            "fail",
            f"Incomplete Anthropic crawler rules: {', '.join(missing_or_invalid)}",
            details={"issues": missing_or_invalid},
        )
    return CheckResult("robots", rel, "pass", "All 5 Anthropic UAs have 'Disallow: /'")


# ---------------------------------------------------------------------------
# 5. Preserved Third-Party Notice / License Check
# ---------------------------------------------------------------------------


def validate_preserved_path(repo: Path, rel_path: str) -> CheckResult:
    rel = posixpath.normpath(rel_path)
    full_path = repo / rel
    if not full_path.exists():
        return CheckResult("preserve", rel, "fail", f"Preserved path is missing: {rel}")
    if full_path.is_file():
        size = full_path.stat().st_size
        if size == 0:
            return CheckResult("preserve", rel, "fail", f"Preserved file is empty (0 bytes): {rel}")
        try:
            raw = full_path.read_bytes()
            if not raw.strip():
                return CheckResult("preserve", rel, "fail", f"Preserved file contains only whitespace: {rel}")
        except OSError as exc:
            return CheckResult("preserve", rel, "fail", f"Cannot read preserved file {rel}: {exc}")
        return CheckResult("preserve", rel, "pass", f"Preserved file exists ({size} bytes)")
    if full_path.is_dir():
        has_non_empty = any(p.is_file() and p.stat().st_size > 0 for p in full_path.rglob("*"))
        if not has_non_empty:
            return CheckResult("preserve", rel, "fail", f"Preserved directory has no non-empty files: {rel}")
        return CheckResult("preserve", rel, "pass", "Preserved directory exists and is non-empty")
    return CheckResult("preserve", rel, "fail", f"Preserved path is neither file nor directory: {rel}")


# ---------------------------------------------------------------------------
# Main Runner & CLI
# ---------------------------------------------------------------------------


def run_checks(
    repo: Path,
    license_file: str = "LICENSE",
    expected_holder: Optional[str] = None,
    require_robots: Sequence[str] = (),
    check_existing_robots: bool = True,
    preserve: Sequence[str] = (),
    manifests: Sequence[str] = (),
    ignore_paths: Sequence[str] = (),
    readme: Optional[str] = None,
    upstream_license: Optional[Path] = None,
) -> Dict[str, Any]:
    repo = repo.resolve()
    if not repo.is_dir():
        raise FileNotFoundError(f"Repository directory does not exist: {repo}")

    license_rel_norm = posixpath.normpath(license_file)
    preserve_norm = [posixpath.normpath(p) for p in preserve]
    preserve_set = set(preserve_norm)

    checks: List[CheckResult] = []

    # 1. LICENSE
    checks.extend(
        validate_license(
            repo=repo,
            license_rel=license_rel_norm,
            expected_holder=expected_holder,
            preserve_set=preserve_set,
            ignore_patterns=ignore_paths,
            upstream_license=upstream_license,
        )
    )

    # 2. Manifests
    if manifests:
        for m_rel in manifests:
            m_norm = posixpath.normpath(m_rel)
            m_path = repo / m_norm
            if not m_path.is_file():
                checks.append(CheckResult("manifest", m_norm, "fail", f"Specified manifest not found: {m_norm}"))
                continue
            if m_path.name == "package.json":
                checks.append(validate_package_json(repo, m_path, license_rel_norm, explicit=True))
            elif m_path.name == "Cargo.toml":
                checks.append(validate_cargo_toml(repo, m_path, license_rel_norm))
            elif m_path.name == "pyproject.toml":
                checks.append(validate_pyproject_toml(repo, m_path, license_rel_norm))
            else:
                checks.append(
                    CheckResult(
                        "manifest",
                        m_norm,
                        "fail",
                        f"Unsupported manifest type {m_path.name!r} (expected package.json, Cargo.toml, or pyproject.toml)",
                    )
                )
    else:
        discovered = discover_files(repo, {"package.json", "Cargo.toml", "pyproject.toml"}, ignore_paths)
        for m_path in discovered:
            if m_path.name == "package.json":
                checks.append(validate_package_json(repo, m_path, license_rel_norm, explicit=False))
            elif m_path.name == "Cargo.toml":
                checks.append(validate_cargo_toml(repo, m_path, license_rel_norm))
            elif m_path.name == "pyproject.toml":
                checks.append(validate_pyproject_toml(repo, m_path, license_rel_norm))

    # 3. README.md
    checks.append(validate_readme(repo, explicit_readme=readme, ignore_patterns=ignore_paths))

    # 4. robots.txt
    checked_robots: Set[str] = set()
    for r_rel in require_robots:
        r_norm = posixpath.normpath(r_rel)
        if r_norm in checked_robots:
            continue
        checked_robots.add(r_norm)
        checks.append(validate_robots_file(repo, r_norm, required=True))

    if check_existing_robots:
        existing_robots = discover_files(repo, {"robots.txt"}, ignore_paths)
        for r_path in existing_robots:
            r_norm = to_posix_rel(r_path, repo)
            if r_norm in checked_robots:
                continue
            checked_robots.add(r_norm)
            checks.append(validate_robots_file(repo, r_norm, required=False))

    # 5. Preserved third-party notices/files
    for p_norm in preserve_norm:
        checks.append(validate_preserved_path(repo, p_norm))

    passed = sum(1 for c in checks if c.status == "pass")
    failed = sum(1 for c in checks if c.status == "fail")
    skipped = sum(1 for c in checks if c.status == "skip")
    errors = [f"[{c.category}] {c.path}: {c.message}" for c in checks if c.status == "fail"]

    return {
        "ok": failed == 0,
        "repo": str(repo),
        "license_file": license_rel_norm,
        "canonical_body_sha256": CANONICAL_BODY_SHA256,
        "summary": {
            "passed": passed,
            "failed": failed,
            "skipped": skipped,
        },
        "checks": [c.to_dict() for c in checks],
        "errors": errors,
    }


def format_human(report: Dict[str, Any]) -> str:
    status_label = "PASS" if report["ok"] else "FAIL"
    lines = [f"MITNC-1.0 License Check: {status_label} (repo: {report['repo']})"]
    for c in report["checks"]:
        tag = c["status"].upper()
        lines.append(f"  [{tag}] {c['category']}: {c['path']} — {c['message']}")
    s = report["summary"]
    lines.append(f"Summary: {s['passed']} passed, {s['failed']} failed, {s['skipped']} skipped")
    return "\n".join(lines)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="check_mitnc.py",
        description="Deterministic MITNC-1.0 ('MIT + NO CLAUDE License') compliance checker.",
    )
    parser.add_argument("--repo", default=".", help="Target repository root directory (default: .)")
    parser.add_argument(
        "--license-file",
        default="LICENSE",
        help="Relative path to the repository license file (default: LICENSE)",
    )
    parser.add_argument(
        "--expected-holder",
        default=None,
        help="Optional expected copyright holder string to require in LICENSE line 4",
    )
    parser.add_argument(
        "--require-robots",
        action="append",
        default=[],
        metavar="PATH",
        help="Relative path to a required robots.txt (or app/robots.ts) file (repeatable)",
    )
    parser.add_argument(
        "--check-existing-robots",
        dest="check_existing_robots",
        action="store_true",
        default=True,
        help="Also validate any existing robots.txt discovered in the repo (default: enabled)",
    )
    parser.add_argument(
        "--no-check-existing-robots",
        dest="check_existing_robots",
        action="store_false",
        help="Skip auto-checking existing robots.txt files not listed via --require-robots",
    )
    parser.add_argument(
        "--preserve",
        action="append",
        default=[],
        metavar="PATH",
        help="Relative path to a third-party license/notice file or dir that must exist and be non-empty (repeatable)",
    )
    parser.add_argument(
        "--manifest",
        action="append",
        default=[],
        metavar="PATH",
        help="Explicit relative path(s) to package manifests to check instead of auto-discovery (repeatable)",
    )
    parser.add_argument(
        "--ignore-path",
        action="append",
        default=[],
        metavar="PATH_OR_GLOB",
        help="Relative path prefix or glob pattern to exclude from auto-discovery (repeatable)",
    )
    parser.add_argument(
        "--readme",
        default=None,
        metavar="PATH",
        help="Explicit relative path to README file to require and validate (default: root README.md if present)",
    )
    parser.add_argument(
        "--upstream-license",
        default=None,
        metavar="PATH",
        help="Optional path to canonical LICENSE.upstream reference file",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON report to stdout",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    try:
        upstream_path = Path(args.upstream_license) if args.upstream_license else None
        report = run_checks(
            repo=Path(args.repo),
            license_file=args.license_file,
            expected_holder=args.expected_holder,
            require_robots=args.require_robots,
            check_existing_robots=args.check_existing_robots,
            preserve=args.preserve,
            manifests=args.manifest,
            ignore_paths=args.ignore_path,
            readme=args.readme,
            upstream_license=upstream_path,
        )
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"MITNC-1.0 License Check: ERROR — {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_human(report))

    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
