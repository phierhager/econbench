"""Create two workspace accounts without putting passwords in shell history."""

import getpass
import argparse
import json
import os
from pathlib import Path
import tempfile

from econbench.login_security import password_hash


def save_accounts(path, users):
    descriptor, name = tempfile.mkstemp(prefix=".users-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as output:
            json.dump(users, output, indent=2)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=Path(".econbench/users.json"))
    parser.add_argument("--hash-existing", action="store_true")
    parser.add_argument("--change-password", metavar="USERNAME")
    parser.add_argument("--reset-passwords", action="store_true", help="Prompt for new passwords for every existing account")
    args = parser.parse_args()
    path = args.file
    if args.hash_existing or args.change_password or args.reset_passwords:
        users = json.loads(path.read_text())
        if args.change_password and args.change_password not in users:
            raise SystemExit("Unknown username.")
        targets = list(users) if args.reset_passwords else ([args.change_password] if args.change_password else [])
        for username in targets:
            password = getpass.getpass(f"New password for {username} (at least 16 characters): ")
            if len(password) < 16 or password != getpass.getpass("Confirm password: "):
                raise SystemExit("Passwords must match and contain at least 16 characters.")
            users[username].pop("password", None)
            users[username]["password_hash"] = password_hash(password)
        for account in users.values():
            if "password" in account:
                account["password_hash"] = password_hash(account.pop("password"))
        save_accounts(path, users)
        print("Passwords stored as salted hashes; usernames and provider permissions preserved.")
        return
    if path.exists():
        raise SystemExit(f"{path} already exists; edit it to change existing accounts.")
    users = {}
    for default, providers in (("researcher", ["anthropic"]), ("guest", [])):
        username = input(f"Username [{default}]: ").strip() or default
        if ":" in username or username in users:
            raise SystemExit("Use distinct usernames without colons.")
        password = getpass.getpass(f"Password for {username} (at least 16 characters): ")
        if len(password) < 16 or password != getpass.getpass("Confirm password: "):
            raise SystemExit("Passwords must match and contain at least 16 characters. No file was written.")
        users[username] = {"password_hash": password_hash(password), "server_providers": providers}
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as output:
        json.dump(users, output, indent=2)
        output.write("\n")
    print(f"Accounts saved to {path.resolve()} (readable only by your OS account).")
    print("Set ECONBENCH_USERS_FILE to this path before starting the server.")


if __name__ == "__main__":
    main()
