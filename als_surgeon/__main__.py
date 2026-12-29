"""Inspect and compare Ableton Live Sets offline."""

import argparse
import sys
from pathlib import Path

from . import files, schema


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("inspect", "decompose", "compare", "validate"):
        command = commands.add_parser(name)
        command.add_argument("path", type=Path)
        if name == "compare":
            command.add_argument("second", type=Path)
        command.add_argument("--output", type=Path)
        command.add_argument("--max-xml-mb", type=int, default=files.DEFAULT_MAX_XML_MIB)
    args = parser.parse_args()
    if args.max_xml_mb <= 0:
        parser.error("--max-xml-mb must be positive")
    limit = args.max_xml_mb * 1024 * 1024
    try:
        inputs = [args.path] + ([args.second] if args.command == "compare" else [])
        if args.output and any(args.output.resolve() == p.expanduser().resolve() for p in inputs):
            raise files.AlsInspectionError("unsafe_output", "output must not overwrite an input")
        if args.command == "inspect":
            result = files.inspect_als(args.path, limit).to_record()
        elif args.command == "decompose":
            result = files.decompose(args.path, limit)
        elif args.command == "compare":
            result = files.compare(args.path, args.second, limit)
        else:
            result = schema.validate(args.path, limit)
        files.write_json(result, args.output)
        return int(args.command == "validate" and result["status"] != "within_definition")
    except files.AlsInspectionError as exc:
        print(f"error [{exc.code}]: {exc}", file=sys.stderr)
    except OSError as exc:
        print(f"error [io_error]: {exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
