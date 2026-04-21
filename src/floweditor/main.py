from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone


def _configure_logging_from_env() -> None:
    """Best-effort logging setup.

    Default behavior remains quiet. Set `FLOWEDITOR_LOG=DEBUG` (or INFO/WARNING)
    to enable logs.
    """

    raw = str(os.environ.get("FLOWEDITOR_LOG", "") or "").strip()
    if not raw:
        return

    level_name = raw.upper()
    level = getattr(logging, level_name, None)
    if not isinstance(level, int):
        # Convenience: allow FLOWEDITOR_LOG=1 to mean DEBUG.
        level = (
            logging.DEBUG if raw.strip() in ("1", "true", "yes", "on") else logging.INFO
        )

    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(level=level)
    else:
        root.setLevel(level)


def _audit_nodes(*, include_legacy: bool) -> None:
    from floweditor.core.nodes import (
        all_node_specs,
        default_registry,
        migrate_node_type_and_payload,
    )

    reg = default_registry()
    categories: dict[str, str] = {}
    registry_types: set[str] = set()
    for nt in reg:
        categories[nt.type_name] = nt.category
        registry_types.add(nt.type_name)

    specs = all_node_specs()
    nodes_out: list[dict[str, object]] = []
    for type_name, spec in specs.items():
        exposed = type_name in registry_types
        if not include_legacy and not exposed:
            continue

        # If this is a legacy type, try to identify its canonical migration target.
        try:
            migrated_type, _migrated_payload = migrate_node_type_and_payload(
                type_name, spec.default_payload or {}
            )
        except Exception:
            migrated_type = type_name

        sockets = [
            {
                "name": s.name,
                "direction": s.direction,
                "kind": s.kind,
                "max_in": s.max_in,
                "data_type": getattr(s, "data_type", None),
            }
            for s in (spec.sockets or ())
        ]
        params = [
            {
                "key": p.key,
                "label": p.label,
                "kind": p.kind,
                "placeholder": p.placeholder,
                "default": p.default,
                "help": getattr(p, "help", ""),
            }
            for p in (spec.params or ())
        ]

        nodes_out.append(
            {
                "type_name": type_name,
                "display_name": spec.display_name,
                "category": categories.get(
                    type_name, "Legacy" if include_legacy else "Other"
                ),
                "exposed_in_palette": exposed,
                "canonical_type_name": type_name if exposed else migrated_type,
                "is_canonical": bool(exposed),
                "description": spec.description,
                "sockets": sockets,
                "params": params,
                "default_payload": spec.default_payload,
            }
        )

    nodes_out.sort(
        key=lambda n: (
            str(n.get("category", "")).lower(),
            str(n.get("display_name", "")).lower(),
            str(n.get("type_name", "")),
        )
    )

    payload = {
        "kind": "floweditor.node_audit",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "node_count": len(nodes_out),
        "include_legacy": bool(include_legacy),
        "nodes": nodes_out,
    }
    print(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False, default=str)
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="floweditor")
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Launch the UI briefly then auto-exit (for CI/smoke checks).",
    )
    parser.add_argument(
        "--audit-nodes",
        action="store_true",
        help="Print a JSON audit of canonical (consolidated) node types/specs to stdout and exit 0.",
    )
    parser.add_argument(
        "--audit-nodes-include-legacy",
        action="store_true",
        help="Include legacy/back-compat node types in the audit output.",
    )
    args = parser.parse_args(argv)

    _configure_logging_from_env()

    if args.audit_nodes:
        _audit_nodes(include_legacy=bool(args.audit_nodes_include_legacy))
        return 0

    # Import Qt only when launching the UI.
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QStyleFactory

    from floweditor.app.main_window import MainWindow

    app = QApplication([sys.argv[0], *(argv or [])])

    # Prefer the native macOS style when available so palettes track system theme.
    try:
        native = QStyleFactory.create("macos") or QStyleFactory.create("macintosh")
        if native is not None:
            app.setStyle(native)
    except Exception:
        pass
    app.setOrganizationName("floweditor")
    app.setOrganizationDomain("local")
    app.setApplicationName("floweditor")

    window = MainWindow(smoke_mode=bool(args.smoke))
    window.show()

    if args.smoke:
        QTimer.singleShot(200, app.quit)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
