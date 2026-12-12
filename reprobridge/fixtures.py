"""Optional, bounded reduction of JSON objects and arrays."""

import json
from collections import deque
from pathlib import Path

from .core import MANIFESTS, matches


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate keys")
    return result


def reduce_fixtures(reducer, files, keep):
    """Breadth-first. Preserve order, avoid duplicate keys, never grow a file."""
    attempts = 0
    for name in sorted(files):
        if (
            not name.endswith(".json")
            or Path(name).name in MANIFESTS
            or matches(name, keep)
            or len(files[name]) > 262144
        ):
            continue
        if reducer.tests >= reducer.max_tests:
            break
        try:
            root = json.loads(files[name].decode("utf8"), object_pairs_hook=unique)
            json.dumps(root, allow_nan=False)
        except (ValueError, RecursionError, OverflowError):
            continue
        todo = deque([(None, None, root)])
        while todo and reducer.tests < reducer.max_tests:
            parent, key, value = todo.popleft()
            if not isinstance(value, (dict, list)) or not value:
                continue
            is_object = isinstance(value, dict)
            items = list(value.items()) if is_object else list(value)

            def try_items(subset):
                nonlocal root, attempts
                attempts += 1
                if attempts > reducer.max_tests + 64:
                    raise StopIteration
                new = dict(subset) if is_object else list(subset)
                previous = root if parent is None else parent[key]
                if parent is None:
                    root = new
                else:
                    parent[key] = new
                data = json.dumps(root, separators=(",", ":"), allow_nan=False).encode()
                if len(data) < len(files[name]) and reducer.test(files | {name: data}):
                    files[name] = data
                    return True
                if parent is None:
                    root = previous
                else:
                    parent[key] = previous
                return False

            try:
                reducer.ddmin(items, try_items)
            except StopIteration:
                return
            current = root if parent is None else parent[key]
            for field, child in current.items() if is_object else enumerate(current):
                if isinstance(child, (dict, list)):
                    todo.append((current, field, child))
