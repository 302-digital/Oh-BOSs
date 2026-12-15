from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Hashable


class Dedup:
    def __init__(self, size: int = 2000):
        self.size = size
        self._seen: OrderedDict[Hashable, bool] = OrderedDict()
        self._lock = threading.Lock()

    def __contains__(self, key: Hashable) -> bool:
        with self._lock:
            return key in self._seen

    def __len__(self) -> int:
        return len(self._seen)

    def first_time(self, key: Hashable) -> bool:
        with self._lock:
            if key in self._seen:
                return False
            self._seen[key] = True
            if len(self._seen) > self.size:
                self._seen.popitem(last=False)
            return True
