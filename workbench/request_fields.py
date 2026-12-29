"""JSON field paths a request body accepts, with no web framework dependency so benchmark_core can use it."""


def field_paths(keys, nested=None):
    """Dotted JSON paths a body accepts: each key, or for a key in `nested`, the paths of the object(s) it holds.

    Arrays add no path segment. The Front Door firewall exclusions and their guard test compare against these.
    """
    nested = nested or {}
    return frozenset(path for key in keys
                     for path in ([f"{key}.{inner}" for inner in nested[key]] if key in nested else [key]))
