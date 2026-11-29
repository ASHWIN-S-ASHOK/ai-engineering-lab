"""Mint a local development token for manual testing (curl / Android emulator).

Usage:
    uv run python -m field_ops_bff.devtoken --sub ravi --tenant tenant-alpha --role field_agent
    uv run python -m field_ops_bff.devtoken --sub meera --tenant tenant-alpha --role supervisor

Requires AUTH_JWT_SECRET in the environment or .env (same value the server uses).
Never use dev tokens outside a local machine.
"""

import argparse

from field_ops_bff.auth import ROLES, mint_token
from field_ops_bff.config import AppSettings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sub", required=True, help="User / service identity.")
    parser.add_argument("--tenant", required=True, help="Tenant the token is scoped to.")
    parser.add_argument(
        "--role", action="append", choices=sorted(ROLES), required=True, dest="roles"
    )
    parser.add_argument("--ttl", type=int, default=3600, help="Lifetime in seconds.")
    args = parser.parse_args()

    print(
        mint_token(
            AppSettings(),
            subject=args.sub,
            tenant_id=args.tenant,
            roles=args.roles,
            ttl_seconds=args.ttl,
        )
    )


if __name__ == "__main__":
    main()
