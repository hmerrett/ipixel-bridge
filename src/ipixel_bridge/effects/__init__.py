"""Effects: seamless animation loops rendered to GIF and played by the panel itself."""

from . import christmas, classic, countdown, test  # noqa: F401  (registers the effects)
from .base import REGISTRY, Effect, Param

__all__ = ["REGISTRY", "Effect", "Param", "get_effect", "list_effects"]


def get_effect(name: str) -> Effect:
    try:
        return REGISTRY[name]
    except KeyError:
        raise KeyError(f"No such effect: {name}") from None


def list_effects() -> list[dict]:
    return [e.as_dict() for e in REGISTRY.values()]
