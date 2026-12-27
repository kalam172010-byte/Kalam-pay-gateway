"""Background worker: Gmail verification + expiry + webhook retries.
Shares SECRET_KEY and DATABASE_URL with the web service. A DB claim/heartbeat
ensures only one runner (worker OR embedded web fallback) polls at a time."""
import os
os.environ.setdefault("EMBEDDED_WORKER", "0")
from app import worker_loop
if __name__ == "__main__":
    print("Kalam Pay Gateway worker started", flush=True)
    worker_loop()
