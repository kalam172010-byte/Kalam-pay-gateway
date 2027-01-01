#!/usr/bin/env python3
"""Update the APK hosted on the Kalam Pay Gateway website — ONE step.

Usage (every new app version):
    python3 tools/update_apk.py /path/to/kalam-pay-gateway-vX.Y.apk \
        --version-name X.Y --version-code N

The GitHub snapshot push only carries UTF-8 text, so the APK is stored
base64-encoded in backend/apk/kalam-pay-gateway.apk.b64 with metadata in
backend/apk/apk.json. The backend serves it at GET /download/apk.
After running this, push backend/apk/kalam-pay-gateway.apk.b64 and
backend/apk/apk.json (plus any other changed files); Render redeploys
and the homepage Download APK button serves the new version.
"""
import argparse, base64, hashlib, json, os, sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
APK_DIR = os.path.join(ROOT, "backend", "apk")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("apk", help="path to the new .apk file")
    ap.add_argument("--version-name", required=True, help='e.g. "2.5"')
    ap.add_argument("--version-code", required=True, type=int, help="e.g. 8")
    args = ap.parse_args()

    with open(args.apk, "rb") as f:
        data = f.read()
    if not data.startswith(b"PK\x03\x04"):
        sys.exit("Not an APK (missing ZIP header): " + args.apk)
    meta = {
        "version_name": args.version_name,
        "version_code": args.version_code,
        "filename": f"kalam-pay-gateway-v{args.version_name}.apk",
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    os.makedirs(APK_DIR, exist_ok=True)
    b64 = base64.encodebytes(data).decode("ascii")
    with open(os.path.join(APK_DIR, "kalam-pay-gateway.apk.b64"), "w") as f:
        f.write(b64)
    with open(os.path.join(APK_DIR, "apk.json"), "w") as f:
        json.dump(meta, f, indent=2)
        f.write("\n")
    # Verify round-trip before declaring success
    back = base64.b64decode(b64)
    assert hashlib.sha256(back).hexdigest() == meta["sha256"] and len(back) == len(data)
    print(f"Hosted APK updated: v{meta['version_name']} (code {meta['version_code']}), "
          f"{meta['size_bytes']} bytes, sha256 {meta['sha256']}")
    print("Next: push backend/apk/kalam-pay-gateway.apk.b64 + backend/apk/apk.json")

if __name__ == "__main__":
    main()
