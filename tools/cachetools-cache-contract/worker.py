"""Observe deterministic cache eviction and expiry with fixed synthetic keys."""

from importlib.metadata import version
import json
import socket
import sys


class Clock:
    now = 0

    def __call__(self):
        return self.now


def exercise_lru(LRUCache):
    cache = LRUCache(maxsize=2)
    cache["alpha"] = "value-a"
    cache["beta"] = "value-b"
    assert cache["alpha"] == "value-a"
    cache["gamma"] = "value-c"
    after_read = sorted(cache)
    cache["alpha"] = "updated-a"
    cache["delta"] = "value-d"
    after_update = sorted(cache)
    return {
        "retained_after_read": after_read,
        "read_then_evicted": sorted({"alpha", "beta"} - set(after_read)),
        "retained_after_update": after_update,
        "update_then_evicted": sorted(set(after_read) - set(after_update)),
        "within_capacity": cache.currsize == cache.maxsize == 2,
    }


def exercise_ttl(TTLCache):
    timer = Clock()
    cache = TTLCache(maxsize=2, ttl=5, timer=timer)
    cache["alpha"] = "value-a"
    timer.now = 2
    cache["beta"] = "value-b"
    timer.now = 4
    cache["alpha"] = "renewed-a"
    timer.now = 5
    alpha_survived_original_deadline = "alpha" in cache and cache["alpha"] == "renewed-a"
    timer.now = 6
    beta_read_before_deadline = cache["beta"] == "value-b"
    timer.now = 7
    beta_visible_at_deadline = "beta" in cache
    first_expired = sorted(key for key, _ in cache.expire())
    timer.now = 8
    alpha_visible_before_new_deadline = "alpha" in cache
    timer.now = 9
    alpha_visible_at_new_deadline = "alpha" in cache
    second_expired = sorted(key for key, _ in cache.expire())
    return {
        "renewal_survives_original_deadline": alpha_survived_original_deadline,
        "read_worked_before_deadline": beta_read_before_deadline,
        "read_did_not_extend_ttl": not beta_visible_at_deadline,
        "first_expired": first_expired,
        "renewed_key_visible_before_deadline": alpha_visible_before_new_deadline,
        "renewed_key_hidden_at_deadline": not alpha_visible_at_new_deadline,
        "second_expired": second_expired,
        "empty_after_both_expire": len(cache) == 0,
    }


def evaluate(wheel, lru_victim, ttl_first_expired):
    sys.path.insert(0, wheel)
    from cachetools import LRUCache, TTLCache

    if version("cachetools") != "8.0.5" or {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise RuntimeError("Unexpected reviewed version or offline network namespace")
    lru = exercise_lru(LRUCache)
    ttl = exercise_ttl(TTLCache)
    lru_consistent = lru["retained_after_read"] == ["alpha", "gamma"] and lru["retained_after_update"] == ["alpha", "delta"]
    ttl_consistent = (
        ttl["renewal_survives_original_deadline"] and ttl["read_worked_before_deadline"]
        and ttl["read_did_not_extend_ttl"] and ttl["renewed_key_visible_before_deadline"]
        and ttl["renewed_key_hidden_at_deadline"] and ttl["second_expired"] == ["alpha"]
        and ttl["empty_after_both_expire"]
    )
    matched = (
        lru_consistent and lru["within_capacity"] and lru["read_then_evicted"] == [lru_victim]
        and lru["update_then_evicted"] == ["gamma"] and ttl_consistent and ttl["first_expired"] == [ttl_first_expired]
    )
    return int(not matched), {
        "status": "matched" if matched else "cache-contract-mismatch", "version": "8.0.5",
        "lru": lru, "ttl": ttl, "network_interfaces": ["lo"],
    }


if __name__ == "__main__":
    status, report = evaluate(*sys.argv[1:])
    print(json.dumps(report, sort_keys=True))
    raise SystemExit(status)
