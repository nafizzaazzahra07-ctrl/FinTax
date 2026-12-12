"""
runlog.py - Activity log for every agent run (the "agent, not chatbot" proof).
Log aktivitas tiap run agent (bukti "ini agent, bukan chatbot").
Each step: name, status, duration, input, output, error -> runs/<run_id>.json
"""
from __future__ import annotations
import json, os, time, uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

RUNS_DIR = Path(os.getenv("RUNS_DIR", Path(__file__).resolve().parent.parent / "runs"))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RunLog:
    def __init__(self, run_id: str | None = None, meta: dict | None = None, on_event=None):
        self.run_id = run_id or datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        self.meta = meta or {}
        self.created_at = _now()
        self.steps: list[dict] = []
        self.on_event = on_event  # callback(step_dict) for live UI updates

    @contextmanager
    def step(self, name: str, tool: str = "", input=None):
        s = {"name": name, "tool": tool, "status": "running", "input": input, "output": None,
             "error": None, "started_at": _now(), "duration_ms": 0}
        self.steps.append(s)
        self._emit(s)
        t0 = time.perf_counter()
        try:
            yield s
            s["status"] = s["status"] if s["status"] not in ("running",) else "done"
        except Exception as e:
            s["status"], s["error"] = "error", f"{type(e).__name__}: {e}"
            raise
        finally:
            s["duration_ms"] = int((time.perf_counter() - t0) * 1000)
            self._emit(s)

    def _emit(self, s):
        if self.on_event:
            try:
                self.on_event(s)
            except Exception:
                pass

    def to_dict(self) -> dict:
        return {"run_id": self.run_id, "created_at": self.created_at, "meta": self.meta, "steps": self.steps}

    def save(self, extra: dict | None = None) -> Path:
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        path = RUNS_DIR / f"{self.run_id}.json"
        data = self.to_dict()
        if extra:
            data["result"] = {k: v for k, v in extra.items() if k != "log"}  # steps are stored once
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        return path


def list_runs(limit: int = 30) -> list[dict]:
    if not RUNS_DIR.exists():
        return []
    items = []
    for p in sorted(RUNS_DIR.glob("*.json"), reverse=True)[:limit]:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            res = d.get("result", {})
            items.append({"run_id": d["run_id"], "created_at": d["created_at"], "meta": d.get("meta", {}),
                          "gross": res.get("summary", {}).get("gross"),
                          "mode": (res.get("tax", {}).get("recommendation") or {}).get("mode")})
        except Exception:
            continue
    return items


def load_run(run_id: str) -> dict:
    return json.loads((RUNS_DIR / f"{run_id}.json").read_text(encoding="utf-8"))


def load_result(run_id: str) -> dict:
    """Full result of a past run (rows, summary, tax, log) for re-opening in the UI."""
    d = load_run(run_id)
    return {**d["result"], "log": d["steps"]}
