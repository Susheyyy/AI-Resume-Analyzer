"""Analysis-local embedding storage shared explicitly with role workers."""

from concurrent.futures import Future
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock

_current = ContextVar("embedding_cache", default=None)


class EmbeddingCache:
    def __init__(self):
        self._lock = Lock()
        self._models = {}
        self._vectors = {}

    def resolve(self, model, texts, encode):
        # Keep the model alive so its identity cannot be recycled during analysis.
        key = id(model)
        with self._lock:
            self._models[key] = model
            vectors = self._vectors.setdefault(key, {})
            missing = {text: Future() for text in dict.fromkeys(texts) if text not in vectors}
            vectors.update(missing)
            requested = [vectors[text] for text in texts]

        # Never hold the cleanup lock during inference or while awaiting another role.
        if missing:
            try:
                rows = encode(model, list(missing))
                if len(rows) != len(missing):
                    raise ValueError("Unexpected embedding count")
            except Exception as error:
                for future in missing.values():
                    future.set_exception(error)
                raise
            for future, row in zip(missing.values(), rows):
                future.set_result(row)
        return [future.result() for future in requested]

    def clear(self):
        with self._lock:
            self._vectors.clear()
            self._models.clear()


def current_cache():
    return _current.get()


@contextmanager
def embedding_scope(shared=None):
    existing = current_cache()
    cache = shared or existing or EmbeddingCache()
    token = _current.set(cache)
    try:
        yield cache
    finally:
        _current.reset(token)
        if shared is None and existing is None:
            cache.clear()
