import copy


def merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    replace = set(override.get("!replace") or ())
    for key, value in override.items():
        if key == "!replace":
            continue
        if value is None:
            out.pop(key, None)
        elif key in replace:
            out[key] = copy.deepcopy(value)
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge(out[key], value)
        elif isinstance(value, list) and isinstance(out.get(key), list):
            for item in value:
                if item not in out[key]:
                    out[key].append(copy.deepcopy(item))
        else:
            out[key] = copy.deepcopy(value)
    return out
