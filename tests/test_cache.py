from backend.services.cache import TTLCache


class TestTTLCache:
    def test_set_and_get(self):
        cache = TTLCache(ttl_seconds=60)
        cache.set("key", "value")
        assert cache.get("key") == "value"

    def test_get_missing_key_returns_none(self):
        cache = TTLCache(ttl_seconds=60)
        assert cache.get("missing") is None

    def test_expired_entry_returns_none(self):
        cache = TTLCache(ttl_seconds=0)
        cache.set("key", "value")
        assert cache.get("key") is None

    def test_entry_valid_before_ttl(self):
        cache = TTLCache(ttl_seconds=600)
        cache.set("key", "value")
        assert cache.get("key") == "value"

    def test_set_overwrites_existing(self):
        cache = TTLCache(ttl_seconds=60)
        cache.set("key", "old")
        cache.set("key", "new")
        assert cache.get("key") == "new"

    def test_clear_removes_all(self):
        cache = TTLCache(ttl_seconds=60)
        cache.set("a", 1)
        cache.set("b", 2)
        cache.clear()
        assert cache.get("a") is None
        assert cache.get("b") is None

    def test_dict_value(self):
        cache = TTLCache(ttl_seconds=60)
        cache.set("key", {"packages": [1, 2, 3]})
        assert cache.get("key") == {"packages": [1, 2, 3]}
