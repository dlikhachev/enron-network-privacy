import argparse
import sys

from . import keys, leakscan

STAGES = ("ingest", "clean", "identity", "analyze", "risk", "report")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="enron_net")
    sub = parser.add_subparsers(dest="command", required=True)
    for stage in STAGES:
        sub.add_parser(stage, help=f"run the {stage} step (not implemented yet)")
    sub.add_parser("pdf", help="render the deliverables as PDF")
    key = sub.add_parser("key", help="create the HMAC key file")
    key.add_argument("--if-missing", action="store_true")
    scan = sub.add_parser("leakscan", help="scan files for leaks")
    scan.add_argument("paths", nargs="*")
    synth = sub.add_parser("synth", help="write the seeded synthetic corpus")
    synth.add_argument("out")
    synth.add_argument("--seed", type=int, default=None)
    args = parser.parse_args(argv)

    if args.command == "ingest":
        from . import ingest

        return ingest.main()
    if args.command == "clean":
        from . import clean

        return clean.main()
    if args.command == "identity":
        from . import identity

        return identity.main()
    if args.command == "analyze":
        from . import analyze

        return analyze.main()
    if args.command == "risk":
        from . import risk

        return risk.main()
    if args.command == "report":
        from . import report

        return report.main()
    if args.command == "pdf":
        from . import pdf

        return pdf.main()
    if args.command in STAGES:
        print(f"{args.command}: not implemented yet", file=sys.stderr)
        return 1
    if args.command == "key":
        return _key(args.if_missing)
    if args.command == "leakscan":
        return leakscan.run(args.paths)
    from . import synth as synth_mod

    synth_mod.write_archive(args.out, args.seed)
    print(f"synth: wrote {args.out}")
    return 0


def _key(if_missing: bool) -> int:
    from . import config

    path = config.key_path()
    if if_missing and path.exists():
        print(f"key: exists at {path}, kept")
        return 0
    try:
        keys.create_key(path)
    except keys.KeyFileError as e:
        print(f"key: {e}", file=sys.stderr)
        return 1
    print(f"key: created {path} (back it up; it is never shown)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
