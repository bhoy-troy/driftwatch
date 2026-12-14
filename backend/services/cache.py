import json
import logging
import time
import zlib
from datetime import UTC, datetime
from typing import Any

from bson import Binary
from pymongo import MongoClient
from pymongo.errors import AutoReconnect

logger = logging.getLogger(__name__)


class TTLCache:
    """MongoDB-backed cache with TTL expiry."""

    def __init__(self, *, ttl_seconds: int = 1200, uri: str = "", collection=None, db_name: str = "Driftwatch"):
        if collection is not None:
            self._col = collection
            self._client = None
        elif uri:
            self._client = MongoClient(uri, socketTimeoutMS=120000, connectTimeoutMS=30000)
            self._col = self._client[db_name]["cache"]
        else:
            # No MongoDB — operate as a no-op cache; app falls back to JSON file.
            logger.warning("No mongo_uri configured; cache disabled")
            self._client = None
            self._col = None
        self._ttl = ttl_seconds

    def get(self, key: str) -> Any | None:
        if self._col is None:
            return None
        logger.info("Getting %s", key)
        doc = self._col.find_one({"_id": key})
        if doc is None:
            return None
        updated = doc["updated_at"]
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=UTC)
        age = (datetime.now(UTC) - updated).total_seconds()
        if age >= self._ttl:
            self._col.delete_one({"_id": key})
            return None
        return json.loads(zlib.decompress(doc["data"]))

    def set(self, key: str, value: Any, _retries: int = 3) -> None:
        if self._col is None:
            return
        logger.info("Setting %s", key)
        compressed = Binary(zlib.compress(json.dumps(value).encode()))
        for attempt in range(1, _retries + 1):
            try:
                self._col.replace_one(
                    {"_id": key},
                    {"_id": key, "data": compressed, "updated_at": datetime.now(UTC)},
                    upsert=True,
                )
                return
            except AutoReconnect:
                if attempt == _retries:
                    raise
                logger.warning("MongoDB write failed, retrying (%s/%s)", attempt, _retries)
                time.sleep(2 * attempt)

    def clear(self) -> None:
        if self._col is None:
            return
        self._col.delete_many({})

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
