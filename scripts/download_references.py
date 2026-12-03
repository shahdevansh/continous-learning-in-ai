"""Fetch primary papers with a reproducible source manifest; no credentials."""
import concurrent.futures
import hashlib
import json
from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
SOURCES = [
    ("eal_bench_v2.pdf", "https://arxiv.org/pdf/2609.01836v2"),
    ("personamem_v3.pdf", "https://arxiv.org/pdf/2608.21381"),
    ("toolsandbox.pdf", "https://arxiv.org/pdf/2408.04682"),
]

def fetch(item):
    name, url = item
    target = ROOT / "references" / "downloads" / name
    target.parent.mkdir(parents=True, exist_ok=True)
    data = urllib.request.urlopen(url, timeout=45).read()
    if not data.startswith(b"%PDF"):
        raise ValueError(f"Not a PDF: {url}")
    target.write_bytes(data)
    return {"name": name, "url": url, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}

if __name__ == "__main__":
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        rows = list(pool.map(fetch, SOURCES))
    (ROOT / "references" / "papers.json").write_text(json.dumps(rows, indent=2) + "\n")
    print(json.dumps(rows, indent=2))
