"""Memory for the desk: which events were already handled.

WARNING: this store lives in the program's memory. On a free Render web service
the program restarts after 15 idle minutes (and on every deploy), so this store
is EMPTY again afterwards. That is on purpose: you will see it happen in the lab
(`started_at` on the status page changes, `remembered` drops to 0), and it is the
reason real systems keep memory in a database.

To keep memory for real, replace this class with one that reads and writes a
database (same four methods) and set its connection string as a secret.
"""
import threading
import time


class MemoryStore:
    def __init__(self):
        self._seen = set()
        self._lock = threading.Lock()
        self.started_at = time.time()

    def seen(self, key):
        with self._lock:
            return key in self._seen

    def mark(self, key):
        with self._lock:
            self._seen.add(key)

    def size(self):
        with self._lock:
            return len(self._seen)

    def clear(self):
        with self._lock:
            self._seen.clear()
