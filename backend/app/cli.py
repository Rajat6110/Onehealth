"""Command line entry points: ``python -m app.cli <command>``."""
import argparse
import logging

from app.db.session import SessionLocal


def main() -> None:
    parser = argparse.ArgumentParser(prog="sentinel")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed", help="Seed roles, reference data and the demo workspace")
    demo = sub.add_parser("demo", help="Seed and load the synthetic demonstration scenario end to end")
    demo.add_argument("--skip-agents", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)

    from app.services.seed import run_seed

    with SessionLocal() as db:
        org = run_seed(db)
        if args.cmd == "demo" and org is not None:
            from app.services.demo import load_demo

            print(load_demo(db, org, run_agents=not args.skip_agents))
    print("done")


if __name__ == "__main__":
    main()
