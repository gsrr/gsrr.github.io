"""Registry of family feature modules.

A new module adds a ModuleDef here (plus its own models/services/router). Family-level
enable/disable state lives in family_modules; a missing row means `default_enabled`.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ModuleDef:
    key: str
    name: str
    default_enabled: bool = True


MODULES: tuple[ModuleDef, ...] = (
    ModuleDef(key="notes", name="家庭便利貼"),
    ModuleDef(key="bank", name="家庭銀行"),
    ModuleDef(key="location", name="家庭位置"),
)

MODULE_KEYS = tuple(m.key for m in MODULES)


def get_module(key: str) -> ModuleDef | None:
    return next((m for m in MODULES if m.key == key), None)
