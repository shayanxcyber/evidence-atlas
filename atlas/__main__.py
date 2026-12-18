import argparse
import json
from pathlib import Path

from .store import Store


def main():
    parser = argparse.ArgumentParser(description="Evidence Atlas")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument(
        "--database", type=Path, help="Workspace database (defaults to ATLAS_DB or .atlas/workspace.sqlite)"
    )
    serve.add_argument("--no-demo", action="store_true", help="Start without importing the demo documents")
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("--database", type=Path, default=Path(".atlas/workspace.sqlite"))
    evaluate.add_argument("--k", type=int, choices=range(1, 11), default=3)
    evaluate.add_argument(
        "--suite", type=Path, help="JSON questions and expected sources for an imported workspace"
    )
    evaluate.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.command == "serve":
        import uvicorn

        from .api import create_app

        uvicorn.run(create_app(args.database, seed=not args.no_demo), host=args.host, port=args.port)
    else:
        if args.suite is not None and not args.database.is_file():
            evaluate.error(f"Workspace {args.database} does not exist. Import your documents first.")
        if args.output is not None and args.output.resolve() in {
            path.resolve() for path in (args.database, args.suite) if path is not None
        }:
            evaluate.error("Use a separate output file for the evaluation receipt.")
        try:
            store = Store(args.database)
            if args.suite is None:
                store.seed()
            result = store.evaluate(args.k, suite_path=args.suite)
        except (OSError, ValueError) as exc:
            evaluate.error(str(exc))
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        keys = ["id", "k", "recall", "mrr", "mean_latency_ms", "corpus_fingerprint"]
        if args.suite is not None:
            keys.append("suite_sha256")
        print(json.dumps({key: result[key] for key in keys}, indent=2))


if __name__ == "__main__":
    main()
