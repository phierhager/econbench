"""Preview Apache hardening; --apply requires sudo and backs up before reloading.

This script is specific to this VM's existing two virtual-host files. It leaves
institutional certificate renewal, SSH, the firewall and access policy alone.
"""

import argparse
from datetime import datetime, timezone
import difflib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def proposed_changes(directory):
    changes = {}
    path = directory / "000-default.conf"
    old = path.read_text()
    new, count = re.subn(
        r"(?m)^\s*DocumentRoot /var/www/html\s*$",
        '\n    # EconBench: use encrypted connections for all visitors.\n'
        '    Redirect permanent / https://econbench.example.org/',
        old,
    )
    if count != 1 and "Redirect permanent / https://econbench.example.org/" not in old:
        raise ValueError("Unexpected HTTP virtual host; review it manually before changing it.")
    if new != old:
        changes[path] = (old, new)
    path = directory / "workspace.example.org.conf"
    old = path.read_text()
    if old.count("<VirtualHost *:443>") != 1 or "127.0.0.1:8005" not in old:
        raise ValueError("Unexpected HTTPS virtual host; review it manually before changing it.")
    new = old
    if "ServerAlias econbench.example.org" not in new:
        new, count = re.subn(
            r"(?m)^(\s*ServerName\s+workspace-host\.cit\.tum\.de)\s*$",
            r"\1\n    ServerAlias econbench.example.org",
            new,
        )
        if count != 1:
            raise ValueError("Unexpected HTTPS hostname configuration.")
    if "# EconBench security controls" not in new:
        controls = '''    # EconBench security controls
    # Discard caller-supplied forwarding chains; mod_proxy adds the real peer.
    RequestHeader unset X-Forwarded-For
    LimitRequestBody 2097152
    ServerSignature Off
    Header onsuccess unset Strict-Transport-Security
    Header always set Strict-Transport-Security "max-age=31536000"
    Header always set X-Content-Type-Options "nosniff"
    Header always set X-Frame-Options "DENY"

'''
        new = new.replace("</VirtualHost>", controls + "</VirtualHost>")
    if new != old:
        changes[path] = (old, new)
    return changes


def atomic_write(path, text):
    descriptor, temporary = tempfile.mkstemp(prefix=".econbench-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as output:
            output.write(text)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    changes = proposed_changes(Path("/etc/apache2/sites-available"))
    if not changes:
        print("Apache hardening is already configured.")
        return
    for path, (old, new) in changes.items():
        print("".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), fromfile=str(path), tofile=str(path))), end="")
    if not args.apply:
        print("\nPreview only. Apply with: sudo python3 scripts/harden_apache.py --apply")
        return
    if os.geteuid() != 0:
        raise SystemExit("Applying these system configuration changes requires sudo.")
    # Refuse to change a server that already has an invalid configuration.
    subprocess.run(["/usr/sbin/apachectl", "configtest"], check=True)
    backup = Path("/etc/apache2/econbench-backups") / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup.mkdir(mode=0o700, parents=True)
    for path in changes:
        target = backup / path.name
        shutil.copy2(path, target)
        target.chmod(0o600)
    try:
        for path, (_, new) in changes.items():
            atomic_write(path, new)
        subprocess.run(["/usr/sbin/apachectl", "configtest"], check=True)
        subprocess.run(["systemctl", "reload", "apache2"], check=True)
    except BaseException:
        for path, (old, _) in changes.items():
            atomic_write(path, old)
        subprocess.run(["/usr/sbin/apachectl", "configtest"], check=True)
        subprocess.run(["systemctl", "reload", "apache2"], check=False)
        raise
    print(f"Apache reloaded. Original configuration saved in {backup}.")


if __name__ == "__main__":
    main()
