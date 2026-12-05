#!/usr/bin/env python3
"""Query official OpenCode Go usage endpoint using local OpenCode auth.

Reads $OPENCODE_API_KEY, ~/.local/share/opencode/auth.json, or `opencode auth export`
(strictly in memory; never prints credentials) and calls:
  GET https://opencode.ai/inference/go/v1/usage
"""
import json
import os
import subprocess
import sys
import urllib.request
import urllib.error


def extract_key(obj):
    if isinstance(obj, list):
        # Prefer active opencode integration with value.access
        for item in obj:
            if isinstance(item, dict) and item.get("active", True):
                val = item.get("value")
                if isinstance(val, dict):
                    for field in ("access", "key", "apiKey", "token"):
                        v = val.get(field)
                        if isinstance(v, str) and v.strip():
                            return v.strip()
        for item in obj:
            res = extract_key(item)
            if res:
                return res
        return None
    if isinstance(obj, dict):
        for k in ("opencode-go", "opencode", "zen", "value"):
            if k in obj:
                res = extract_key(obj[k])
                if res:
                    return res
        for field in ("access", "key", "apiKey", "api_key", "token", "accessToken", "access_token"):
            v = obj.get(field)
            if isinstance(v, str) and v.strip():
                return v.strip()
    return None


def get_key():
    if os.environ.get("OPENCODE_API_KEY"):
        return os.environ["OPENCODE_API_KEY"].strip()
    auth_path = os.path.expanduser("~/.local/share/opencode/auth.json")
    if os.path.isfile(auth_path):
        try:
            with open(auth_path, "r", encoding="utf-8") as f:
                res = extract_key(json.load(f))
                if res:
                    return res
        except Exception:
            pass
    try:
        out = subprocess.check_output(
            ["opencode", "auth", "export"],
            stderr=subprocess.DEVNULL,
            timeout=10,
        ).decode("utf-8", errors="replace")
        res = extract_key(json.loads(out))
        if res:
            return res
    except Exception:
        pass
    return None


def main():
    key = get_key()
    if not key:
        print("ERROR: no opencode-go/opencode key found via env, auth.json, or opencode auth export", file=sys.stderr)
        sys.exit(2)
    try:
        proc = subprocess.run(
            ["curl", "-sS", "-f", "-K", "-", "https://opencode.ai/inference/go/v1/usage"],
            input=f'header = "Authorization: Bearer {key}"\nheader = "Accept: application/json"\n'.encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=15,
        )
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        out = proc.stdout.decode("utf-8", errors="replace").strip()
        print(f"curl rc={proc.returncode}: {err} {out[:300]}", file=sys.stderr)
        sys.exit(1)
    body = proc.stdout.decode("utf-8", errors="replace")
    try:
        parsed = json.loads(body)
    except Exception:
        print(body)
        return
    u = parsed.get("usage", {})
    r = u.get("rolling", {}).get("percent", 0)
    w = u.get("weekly", {}).get("percent", 0)
    m = u.get("monthly", {}).get("percent", 0)
    if "--max-pct" in sys.argv:
        print(int(max(r, w, m)))
    elif "--summary" in sys.argv:
        print(f"rolling={r}% weekly={w}% monthly={m}% max={max(r,w,m)}%")
    else:
        print(json.dumps(parsed, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
