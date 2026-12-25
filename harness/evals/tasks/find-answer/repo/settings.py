"""Loads config/base.yaml, then config/<env>.yaml over it. A `port_env` key names an environment variable
that, when set, replaces that service's port."""
import os

import yaml


def load(env: str) -> dict:
    with open("config/base.yaml") as f:
        cfg = yaml.safe_load(f)
    try:
        with open(f"config/{env}.yaml") as f:
            for service, values in (yaml.safe_load(f) or {}).items():
                cfg.setdefault(service, {}).update(values)
    except FileNotFoundError:
        pass
    for values in cfg.values():
        name = values.pop("port_env", None)
        if name and os.environ.get(name):
            values["port"] = int(os.environ[name])
    return cfg
