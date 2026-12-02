"""Ask each example question once through the running API, so visitors get stored answers.

    python scripts/warm_examples.py https://secqa.example.com

Each example that needs the model costs one model call (once); after that it is served from the
answers table for free. Refusal examples cost nothing. Run it after deploying, or after the
answer prompt changes (a new prompt hash means new cache keys).
"""

from __future__ import annotations

import json
import sys
import urllib.request


def main(base: str) -> int:
    with urllib.request.urlopen(f"{base}/api/examples", timeout=30) as r:
        examples = json.load(r)["examples"]
    for e in examples:
        if e["cached"]:
            print(f"already stored: {e['question']}")
            continue
        req = urllib.request.Request(
            f"{base}/api/ask",
            data=json.dumps({"question": e["question"]}).encode(),
            headers={"content-type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=180) as r:
            body = r.read().decode()
        final = [b for b in body.split("\n\n") if b.startswith("event: final")]
        status = "answered" if final else "NO FINAL EVENT"
        print(f"{status}: {e['question']}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1].rstrip("/")))
