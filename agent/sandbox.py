"""
sandbox.py - Sandbox runner interface + implementations (adapter pattern).
Antarmuka runner sandbox + implementasi (pola adapter).

Pipeline depends ONLY on SandboxRunner. Swap implementation with env SANDBOX=local|sandcovery.
Pipeline hanya bergantung pada SandboxRunner. Ganti dengan env SANDBOX.
"""
from __future__ import annotations
import json, os, subprocess, sys
from abc import ABC, abstractmethod
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class SandboxRunner(ABC):
    name = "abstract"

    @abstractmethod
    def parse_csv(self, csv_bytes: bytes) -> dict:
        """Return {'rows': [...], 'rejected': [...]} or raise RuntimeError."""


class LocalRunner(SandboxRunner):
    """Runs the parser in a separate Python process with a timeout (poor-man's sandbox).
    Menjalankan parser di proses Python terpisah dengan timeout (sandbox sederhana)."""
    name = "local-subprocess"

    def __init__(self, timeout: int = 30):
        self.timeout = timeout

    def parse_csv(self, csv_bytes: bytes) -> dict:
        proc = subprocess.run(
            [sys.executable, "-m", "agent.ingest_script"],
            input=csv_bytes.decode("utf-8", errors="replace"),
            capture_output=True, text=True, cwd=ROOT, timeout=self.timeout,
        )
        try:
            out = json.loads(proc.stdout or "{}")
        except json.JSONDecodeError:
            raise RuntimeError(f"parser crashed: {proc.stderr[:300]}")
        if proc.returncode != 0 or "error" in out:
            raise RuntimeError(out.get("error", proc.stderr[:300]))
        return out


class SandcoveryRunner(SandboxRunner):
    """Runs the parser inside a real Sandcovery cloud sandbox (pip install sandcovery, needs SANDCOVERY_API_KEY).
    Menjalankan parser di dalam sandbox cloud Sandcovery asli (butuh SANDCOVERY_API_KEY).

    Flow / Alur: create sandbox -> write ingest_script.py + input.csv -> exec -> read stdout JSON -> destroy.
    SDK calls follow the official docs: sandboxes.create / write_file / exec / destroy;
    ExecResult has exit_code, stdout, stderr, duration_ms.
    """
    name = "sandcovery"
    SLUG = os.getenv("SANDCOVERY_SLUG", "sandcovery/2x4")   # smallest preset from the quickstart
    TTL = 300                                                # seconds; the sandbox self-destructs anyway
    CMD = ('PY=$(command -v python3 || command -v python); '
           '"$PY" /tmp/work/ingest_script.py < /tmp/work/input.csv')

    def __init__(self, client_factory=None):
        self._factory = client_factory  # injectable for tests / bisa diganti saat tes

    def parse_csv(self, csv_bytes: bytes) -> dict:
        script = (ROOT / "agent" / "ingest_script.py").read_text(encoding="utf-8")
        if self._factory is not None:
            cm = self._factory()
        else:
            from sandcovery import Sandcovery  # imported lazily: optional dependency
            cm = Sandcovery()
        with cm as sc:
            sandbox = sc.sandboxes.create(slug=self.SLUG, ttl_seconds=self.TTL)
            try:
                sc.sandboxes.write_file(sandbox.id, "/tmp/work/ingest_script.py", script)
                sc.sandboxes.write_file(sandbox.id, "/tmp/work/input.csv", csv_bytes)
                res = sc.sandboxes.exec(sandbox.id, self.CMD)
            finally:
                try:
                    sc.sandboxes.destroy(sandbox.id)
                except Exception:  # noqa: BLE001 - never mask the real error
                    pass
        try:
            out = json.loads(res.stdout or "{}")
        except json.JSONDecodeError:
            raise RuntimeError(f"sandbox parser output invalid (exit {res.exit_code}): {(res.stderr or '')[:300]}")
        if res.exit_code != 0 or "error" in out:
            raise RuntimeError(out.get("error") or f"sandbox exit {res.exit_code}: {(res.stderr or '')[:300]}")
        out["sandbox_ms"] = res.duration_ms
        out["sandbox_id"] = sandbox.id
        return out


class FallbackRunner(SandboxRunner):
    """Try the cloud sandbox first, fall back to local so a demo never dies. The Activity log shows which ran.
    Coba sandbox cloud dulu, jatuh ke lokal agar demo tidak mati. Activity log menunjukkan yang dipakai."""

    def __init__(self, primary: SandboxRunner, fallback: SandboxRunner):
        self.primary, self.fallback = primary, fallback
        self.name = primary.name
        self.last_via, self.last_error = primary.name, None

    def parse_csv(self, csv_bytes: bytes) -> dict:
        try:
            out = self.primary.parse_csv(csv_bytes)
            self.last_via, self.last_error = self.primary.name, None
            return out
        except Exception as e:  # noqa: BLE001
            self.last_via, self.last_error = self.fallback.name, f"{type(e).__name__}: {e}"
            return self.fallback.parse_csv(csv_bytes)


def get_runner() -> SandboxRunner:
    if os.getenv("SANDBOX", "local").lower() == "sandcovery":
        return FallbackRunner(SandcoveryRunner(), LocalRunner())
    return LocalRunner()
