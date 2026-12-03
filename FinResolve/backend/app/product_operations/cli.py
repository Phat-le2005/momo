"""Trusted local entry point. Never exported as an HTTP provisioning route."""

import argparse

from app.db.session import get_sessionmaker
from app.product_operations.workspace import provision, update_lifecycle


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("install")
    create.add_argument("merchant")
    create.add_argument("commerce_session")
    create.add_argument("commerce_epoch", type=int)
    create.add_argument("--days", type=int, default=30)
    create.add_argument("--max-cases", type=int, default=100)
    for name in ("renew", "revoke"):
        command = sub.add_parser(name)
        command.add_argument("workspace")
        command.add_argument("revision", type=int)
        if name == "renew":
            command.add_argument("--days", type=int, default=30)
    args = parser.parse_args()
    with get_sessionmaker()() as db:
        if args.command == "install":
            row = provision(
                db,
                args.merchant,
                args.commerce_session,
                args.commerce_epoch,
                args.days,
                args.max_cases,
            )
        else:
            row = update_lifecycle(
                db, args.workspace, args.revision, renew_days=getattr(args, "days", None)
            )
        db.commit()
        print(row.id, row.revision, row.status)


if __name__ == "__main__":
    main()
