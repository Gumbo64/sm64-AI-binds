"""Public CLI paths, compatibility spellings and ownership of argument parsing."""
import argparse
from typing import NamedTuple


DAILY = {
    "doctor": "Check the environment and binary freshness",
    "status": "Show incumbents, visits and active searches",
    "run": "Launch a bounded atlas search",
    "diagnose": "Explain a run's progress and failures",
    "verify": "Verify a replay from frame 0",
    "inspect": "Inspect replay frames and live objects",
    "diff": "Find the first replay divergence",
    "audit-atlas": "Audit atlas coverage and lens telemetry",
}
MAINTENANCE = {
    "publish": "Verify and publish viewer results",
    "review-core": "Review changes to the core engine",
    "install-hooks": "Install the local pre-push checks",
}


def is_local(argv):
    return bool(argv and argv[0] in ("review-core", "install-hooks"))


class Leaf(NamedTuple):
    owner: str  # original args.cmd and handler name
    mode: str = "native"


GROUPS = {
    "m64": {
        "slice": Leaf("slice"), "fix-header": Leaf("fix-header"), "export": Leaf("export"),
        "phases": Leaf("phases"), "viewer-url": Leaf("viewer-url"),
        "convert-cam": Leaf("convert-cam", "script"),
        "console-check": Leaf("console-check"),
    },
    "splice": {
        "handoff": Leaf("handoff"), "rephase": Leaf("rephase"),
        "auto": Leaf("autosplice", "python"), "bench": Leaf("splice-bench", "python"),
    },
    "gate": {
        "invariance": Leaf("invariance"), "rng-budget": Leaf("rng-budget"),
        "census": Leaf("seed-census", "python"), "map": Leaf("gate-map", "python"),
        "plan-route": Leaf("plan-route"), "midlevel-0f": Leaf("midlevel-0f", "python"),
    },
    "vi": {
        "score": Leaf("vi-score", "scorer"), "bench": Leaf("vi-score", "scorer"),
        "self-test": Leaf("vi-score", "scorer"), "proxy": Leaf("vi-proxy", "script"),
        "lag-post": Leaf("lag-post", "script"),
    },
}
# These two groups already have native action parsers with shared options.
ACTIONS = {
    "gpu": ("status", "start", "mitm", "midlevel", "basins", "reorg", "screen", "stitch",
            "db-ingest", "db-solve", "dag"),
    "archive": ("status", "list", "push", "pull", "sync-db", "offload-old"),
}
ALIASES = {leaf.owner: (group, verb) for group, verbs in GROUPS.items() for verb, leaf in verbs.items()
           if leaf.mode != "scorer" or verb == "score"}


def normalize_argv(argv):
    """Expand only argv[0]. Everything else, including separators, is opaque."""
    argv = list(argv)
    if argv and argv[0] in ALIASES:
        return [*ALIASES[argv[0]], *argv[1:]]
    return argv


def help_text():
    lines = ["Daily loop"]
    lines.extend(f"  {name:<15} {desc}" for name, desc in DAILY.items())
    lines.extend(["", "Verb groups"])
    for group, actions in {**GROUPS, **ACTIONS}.items():
        lines.append(f"  {group:<15} {' | '.join(actions)}")
    lines.extend(["", "Maintenance"])
    lines.extend(f"  {name:<15} {desc}" for name, desc in MAINTENANCE.items())
    return "\n".join(lines)


def prepare(argv):
    """Return the native parser's argv and an untouched delegate/engine tail."""
    legacy = bool(argv and argv[0] in ALIASES)
    args = normalize_argv(argv)
    leaf = GROUPS.get(args[0], {}).get(args[1]) if len(args) >= 2 else None
    if leaf and (leaf.mode == "python" or (leaf.mode != "native" and not legacy)):
        tail = args[2:]
        if legacy and "--" in tail:
            # Old Python delegates also accepted the separator after positionals.
            tail.remove("--")
        elif tail[:1] == ["--"]:
            tail = tail[1:]
        if leaf.mode == "scorer":
            tail = [args[1], *tail]
        return args[:2], tail
    # Legacy script wrappers parse their own --help, --json and positional
    # extras. In particular vi-score's caller already supplied the action.
    if "--" in args:
        split = args.index("--")
        return args[:split], args[split + 1:]
    return args, []


class ConsistentValue(argparse.Action):
    """Support both flag spellings without silently overriding a conflicting one."""

    def __call__(self, parser, namespace, values, option_string=None):
        seen = vars(namespace).setdefault("_spellings", {}).setdefault(self.dest, [])
        for other in seen:
            if other != option_string and getattr(namespace, self.dest) != values:
                raise argparse.ArgumentError(self, f"conflicts with {other}")
        if option_string not in seen:
            seen.append(option_string)
        setattr(namespace, self.dest, values)
