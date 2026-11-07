"""Inert replacement for `diskcache` in the Dure build.

llama-cpp-python imports diskcache only for its optional disk cache, which Dure never uses.
diskcache <= 5.6.3 unpickles cache files (PYSEC-2026-2447: code execution for anyone who can
write to the cache folder). Shipping this stub removes that code path entirely.
"""


class Cache:  # noqa: D101
    def __init__(self, *a, **k):
        raise RuntimeError("disk caches are disabled in Dure")
