"""
Smoke test: run the CSV parser inside a REAL Sandcovery sandbox.
Uji asap: jalankan parser CSV di sandbox Sandcovery ASLI.

  export SANDCOVERY_API_KEY=ak_...
  python scripts/check_sandcovery.py
"""
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

if not os.getenv("SANDCOVERY_API_KEY"):
    sys.exit("Set SANDCOVERY_API_KEY first (dashboard -> Create Key).")

from agent.sandbox import SandcoveryRunner  # noqa: E402

t0 = time.time()
out = SandcoveryRunner().parse_csv((ROOT / "sample_data" / "freelancer_clean.csv").read_bytes())
print(f"OK: {len(out['rows'])} rows parsed in sandbox {out.get('sandbox_id')} "
      f"(exec {out.get('sandbox_ms')} ms, total {time.time() - t0:.1f}s)")
