"""
Shared .env loader for all plugin scripts.

Search order (first hit wins):
  1. $AIRC_ENV_FILE explicit override
  2. ./.env  (cwd — typically the project where user invoked the skill)
  3. <session>/.env  (per-session override, if SESSION_DIR env var is set)
  4. ~/.claude/plugins/ai-rough-cut-video/.env  (plugin install dir)

Then exports any values found into os.environ.

Use:
  from _common.env_loader import load_env
  load_env()  # call once at script startup
"""
from __future__ import annotations

import os
from pathlib import Path


def _candidate_paths() -> list[Path]:
    candidates: list[Path] = []
    override = os.environ.get("AIRC_ENV_FILE")
    if override:
        candidates.append(Path(override))
    candidates.append(Path.cwd() / ".env")
    session = os.environ.get("AIRC_SESSION_DIR")
    if session:
        candidates.append(Path(session) / ".env")
    home = Path.home()
    candidates.append(home / ".claude" / "plugins" / "ai-rough-cut-video" / ".env")
    # de-dup while preserving order
    seen = set()
    out = []
    for p in candidates:
        rp = str(p.resolve()) if p.exists() else str(p)
        if rp in seen:
            continue
        seen.add(rp)
        out.append(p)
    return out


def load_env(verbose: bool = False) -> Path | None:
    """Load the first .env found in the candidate paths. Returns the path used, or None."""
    try:
        from dotenv import load_dotenv  # type: ignore
    except ImportError:
        if verbose:
            print("[env_loader] python-dotenv not installed; relying on os.environ only")
        return None
    for p in _candidate_paths():
        if p.exists() and p.is_file():
            load_dotenv(dotenv_path=str(p), override=False)
            if verbose:
                print(f"[env_loader] loaded {p}")
            return p
    if verbose:
        print("[env_loader] no .env found in candidates")
    return None
