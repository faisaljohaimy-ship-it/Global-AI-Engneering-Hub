"""Deterministic accounting and selection for every reviewed GAIE skill.

The fabric plans skills; it never invokes a host, installs dependencies, grants
permissions or treats selection as execution evidence. Standard library only so it
can be vendored with the router. SPDX-License-Identifier: MIT.
"""

from contextlib import contextmanager
from contextvars import ContextVar
from functools import cache
import json
import pathlib
import re


HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
_ID = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
_LAYER = re.compile(r"L(?:0[1-9]|1[0-2])")
_PINNED_SKILLS = None
_POLICY_LOADER = ContextVar("gaie_skill_policy_loader", default=None)
_DISCOVERY_FILES = {
    "hub-capabilities": ("registry.json",),
    "priority-capability-selection": ("priority-capability-packs.json", "registry.json"),
}
_HUB_SUPPORT = {
    "chromium-engineering", "cinematic-production", "digital-motion", "engineering-mock-bridge",
    "nextgen-intelligence", "project-onboarding", "ultra-context-optimization",
}
_OPTIONAL_PACKS = {
    "engineering-sdk": ("engineering-sdk", ("sdk/engineering_sdk.py", "sdk/capabilities.json",
                                           "sdk/tool-registry.json", "sdk/integrations.json", "sdk/VERSION")),
    "headroom-context-engineering": ("headroom-context", ("headroom/headroom_context.py",
                                                        "headroom/headroom_worker.py", "headroom/README.md",
                                                        "headroom/requirements.lock", "headroom/requirements.txt")),
    "universal-motion": ("motion-sdk", ("vendor/os-motion/packages/motion-sdk/index.mjs",
                                        "vendor/os-motion/motion-library/expansion/catalog.mjs",
                                        "vendor/os-motion/motion-library/expansion/families.mjs",
                                        "vendor/os-motion/motion-library/expansion/systems.mjs",
                                        "vendor/os-motion/motion-library/expansion/geometry.mjs",
                                        "vendor/os-motion/motion-library/expansion/definitions.json")),
}


class SkillFabricError(ValueError):
    pass


def _pairs(rows):
    result = {}
    for key, value in rows:
        if key in result:
            raise SkillFabricError("duplicate JSON key")
        result[key] = value
    return result


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_pairs)


def _paths():
    if HERE.name == "engine":
        return HERE / "skill-fabric.json", HERE.parents[1]
    if HERE.name == "gaie" and HERE.parent.name == ".engineering":
        return HERE / "skill-fabric.json", HERE.parents[1] / ".claude/skills"
    return ROOT / "governance/policies/skill-fabric.json", ROOT / "skills"


def bind_pinned_inventory(names):
    """Use verified Git tree metadata inside the one-shot native hook process."""
    global _PINNED_SKILLS
    if _PINNED_SKILLS is not None or any(not _ID.fullmatch(name) for name in names):
        raise SkillFabricError("invalid pinned skill inventory")
    _PINNED_SKILLS = frozenset(names)


def instructions_available(name):
    return _available(_paths()[1], name)


def _skill_ids(skill_root):
    if _PINNED_SKILLS is not None:
        return sorted(_PINNED_SKILLS)
    if not skill_root.is_dir() or skill_root.is_symlink():
        raise SkillFabricError("canonical skill directory is missing or linked")
    result = []
    for parent in skill_root.iterdir():
        if _ID.fullmatch(parent.name) and _available(skill_root, parent.name):
            result.append(parent.name)
    return sorted(result)


def _available(skill_root, name):
    """A reviewed skill is a real directory containing one real instruction file."""
    if _PINNED_SKILLS is not None:
        return name in _PINNED_SKILLS
    parent = skill_root / name
    skill = parent / "SKILL.md"
    return (not skill_root.is_symlink() and not skill_root.parent.is_symlink()
            and parent.is_dir() and not parent.is_symlink() and skill.is_file() and not skill.is_symlink())


def _regular_resource(root, relative):
    path = root / relative
    parents = path.relative_to(root).parents
    return not any((root / parent).is_symlink() for parent in parents) and not path.is_symlink() and path.is_file()


def _portable_support(name):
    """Describe missing local support without fetching, registering or running it."""
    if HERE.name != "engine" and (HERE.name, HERE.parent.name) != ("gaie", ".engineering"):
        return None, False
    missing = [relative for relative in _DISCOVERY_FILES.get(name, ()) if not _regular_resource(HERE, relative)]
    if missing:
        return f"portable discovery files missing or linked: {', '.join(missing)}", False
    if name == "gaie-cinematic":
        return "cinematic execution requires inventory, capability and renderer files from the reviewed pinned Hub", False
    if name in _HUB_SUPPORT:
        return "requires a separate checkout of the reviewed pinned Hub", True
    pack_skill = "engineering-sdk" if name == "gaie-release" else name
    if pack_skill in _OPTIONAL_PACKS:
        pack, files = _OPTIONAL_PACKS[pack_skill]
        if HERE.name == "gaie" and all(_regular_resource(HERE.parent, relative) for relative in files):
            return None, False
        return f"requires verified pack:{pack} in the registered project or the reviewed pinned Hub", name != "gaie-release"
    return None, False


@contextmanager
def reuse_policy():
    """Reuse one lazy, validated policy read only for the current routing request."""
    token = _POLICY_LOADER.set(cache(_load_policy))
    try:
        yield
    finally:
        _POLICY_LOADER.reset(token)


def load():
    loader = _POLICY_LOADER.get()
    return (loader or _load_policy)()


def _load_policy():
    """Load and validate the closed policy against the actual skill catalog."""
    policy_path, skill_root = _paths()
    if not policy_path.is_file() or policy_path.is_symlink():
        raise SkillFabricError("skill fabric policy is missing or linked")
    data = _load(policy_path)
    if not isinstance(data, dict) or data.get("schema_version") != 1 or not isinstance(data.get("skills"), list):
        raise SkillFabricError("invalid skill fabric schema")
    intents, focuses = data.get("intents"), data.get("focus")
    if not isinstance(intents, list) or not intents or len(intents) != len(set(intents)):
        raise SkillFabricError("invalid skill fabric intents")
    if not isinstance(focuses, list) or len(focuses) != len(set(focuses)):
        raise SkillFabricError("invalid skill fabric focus values")
    names = set()
    allowed = {"id", "layers", "baseline", "intents", "focus_any", "scopes", "comprehensive", "role", "reason",
               "triggers", "local_tool", "evidence_inputs"}
    for row in data["skills"]:
        if not isinstance(row, dict) or not {"id", "layers", "role", "reason"} <= set(row) or not set(row) <= allowed:
            raise SkillFabricError("invalid skill row fields")
        name = row["id"]
        if not isinstance(name, str) or not _ID.fullmatch(name) or name in names:
            raise SkillFabricError("invalid or duplicate skill id")
        if not isinstance(row["layers"], list) or not row["layers"] or not all(
            isinstance(layer, str) and _LAYER.fullmatch(layer) for layer in row["layers"]
        ):
            raise SkillFabricError(f"invalid layers for {name}")
        if not all(isinstance(row[key], str) and row[key].strip() for key in ("role", "reason")):
            raise SkillFabricError(f"invalid role or reason for {name}")
        baseline = row.get("baseline", False)
        row_intents = row.get("intents", [])
        if not isinstance(baseline, bool) or not isinstance(row_intents, list) or bool(baseline) == bool(row_intents):
            raise SkillFabricError(f"{name} needs exactly one of baseline or intents")
        if any(value not in intents for value in row_intents):
            raise SkillFabricError(f"unknown intent for {name}")
        for key, universe in (("focus_any", focuses), ("scopes", ("standard", "focused", "comprehensive", "performance", "self-healing", "media"))):
            values = row.get(key, [])
            if not isinstance(values, list) or len(values) != len(set(values)) or any(value not in universe for value in values):
                raise SkillFabricError(f"invalid {key} for {name}")
        if not isinstance(row.get("comprehensive", False), bool):
            raise SkillFabricError(f"invalid comprehensive flag for {name}")
        if "triggers" in row:
            groups = row["triggers"]
            if (baseline or not isinstance(groups, list) or not 1 <= len(groups) <= 4
                    or any(not isinstance(group, list) or not 1 <= len(group) <= 12
                           or any(not isinstance(token, str) or not token.isalnum() or len(token) > 40
                                  for token in group) for group in groups)):
                raise SkillFabricError(f"invalid on-demand trigger groups for {name}")
        if "local_tool" in row:
            tool = row["local_tool"]
            if ("triggers" not in row or not isinstance(tool, str)
                    or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*", tool)):
                raise SkillFabricError(f"invalid local tool for {name}")
        names.add(name)
    # A host skill directory is shared with the user and other plugins. Foreign
    # skills coexist there and are outside this policy. The canonical hub catalog,
    # however, is closed: a newly added local skill must be classified explicitly.
    if HERE.name not in {"engine", "gaie"}:
        unclassified = sorted(set(_skill_ids(skill_root)) - names)
        if unclassified:
            raise SkillFabricError(f"unclassified canonical skills: {unclassified}")
    return data, skill_root


def _selected(row, intent, focus, scope):
    if "triggers" in row:
        return False, "requires explicit on-demand match"
    if row.get("baseline"):
        return True, "baseline"
    if intent is None or intent not in row.get("intents", []):
        return False, "intent does not require this skill"
    if row.get("scopes") and scope not in row["scopes"]:
        return False, "request scope does not require this skill"
    wanted = row.get("focus_any", [])
    if wanted and not set(wanted).intersection(focus) and not (row.get("comprehensive") and scope == "comprehensive"):
        return False, "request focus does not require this skill"
    return True, "intent-policy"


def on_demand_skill(tokens, intent):
    """Resolve one explicitly matched skill after the router checks scope."""
    from .on_demand import Index

    policy, root = load()
    candidates = (row for row in policy["skills"] if "triggers" in row)
    selected = Index(candidates).select(tokens, intent, require_unique=True)
    if selected and _available(root, selected["id"]):
        return selected
    return None


def plan(intent=None, focus=None, scope="standard"):
    """Return complete, ordered accounting for every canonical skill."""
    data, skill_root = load()
    if intent is not None and intent not in data["intents"]:
        raise SkillFabricError(f"unknown intent: {intent}")
    focus = sorted(set(focus or []))
    if any(value not in data["focus"] for value in focus):
        raise SkillFabricError("unknown request focus")
    selected, not_applicable, blockers = [], [], []
    for row in data["skills"]:
        applies, mode = _selected(row, intent, focus, scope)
        instruction = _available(skill_root, row["id"])
        support, defer = _portable_support(row["id"])
        available = instruction and support is None
        item = {
            "skill": row["id"],
            "available": available,
            "instructions_available": instruction,
            "executed": False,
            "layers": list(row["layers"]),
            "role": row["role"],
        }
        if support is not None:
            item["availability_detail"] = support
        if applies and instruction and defer:
            item.update(reason="supporting files are unavailable in this portable layout")
            not_applicable.append(item)
            continue
        if applies:
            item.update(selection=mode, reason=row["reason"])
            selected.append(item)
            if not available:
                detail = f" ({support})" if instruction and support else ""
                blockers.append(f"selected skill is unavailable: {row['id']}{detail}")
        else:
            item.update(reason=mode)
            not_applicable.append(item)
    count = len(data["skills"])
    return {
        "schema_version": 1,
        "policy_version": data["policy_version"],
        "catalog_count": count,
        "selected_count": len(selected),
        "not_applicable_count": len(not_applicable),
        "selected": selected,
        "not_applicable": not_applicable,
        "coverage_complete": len(selected) + len(not_applicable) == count,
        "ready": not blockers,
        "blockers": blockers,
        "selection_is_execution": False,
        "evidence_boundary": "Selection proves policy applicability only; host discovery, invocation and execution require separate evidence."
    }

