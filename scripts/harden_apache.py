"""Preview Apache hardening; --apply requires sudo and backs up before reloading.

Use this helper with a default HTTP site and a named HTTPS virtual host
that already proxies EconBench to a loopback address.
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


def proposed_changes(directory, hostname, https_site):
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?", hostname):
        raise ValueError("Expected a hostname without a scheme, port or path.")
    if Path(https_site).name != https_site or not https_site.endswith(".conf") or https_site == "000-default.conf":
        raise ValueError("Expected the filename of a separate HTTPS virtual host.")

    changes = {}
    path = directory / "000-default.conf"
    old = path.read_text()
    redirect = f"Redirect permanent / https://{hostname}/"
    new, count = re.subn(
        r"(?m)^\s*DocumentRoot /var/www/html\s*$",
        "\n    # EconBench: use encrypted connections for all visitors.\n"
        f"    {redirect}",
        old,
    )
    if count != 1 and redirect not in old:
        raise ValueError("Unexpected HTTP virtual host; review it manually before changing it.")
    if new != old:
        changes[path] = (old, new)
    path = directory / https_site
    old = path.read_text()
    proxy = re.search(r"(?mi)^[ \t]*ProxyPass[ \t]+/[ \t]+http://127\.0\.0\.1:[0-9]+/?(?=[ \t]|$)", old)
    if old.count("<VirtualHost *:443>") != 1 or not proxy:
        raise ValueError("Unexpected HTTPS virtual host; review it manually before changing it.")
    new = old
    configured_names = re.findall(r"(?mi)^[ \t]*Server(?:Name|Alias)[ \t]+([^\n]+)", new)
    if not any(hostname.lower() in names.lower().split() for names in configured_names):
        new, count = re.subn(
            r"(?mi)^([ \t]*ServerName[ \t]+\S+[ \t]*)$",
            rf"\1\n    ServerAlias {hostname}",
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
    parser.add_argument("--hostname", required=True, help="Public hostname for EconBench")
    parser.add_argument("--https-site", required=True, help="HTTPS configuration filename in sites-available")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    changes = proposed_changes(Path("/etc/apache2/sites-available"), args.hostname, args.https_site)
    if not changes:
        print("Apache hardening is already configured.")
        return
    for path, (old, new) in changes.items():
        print("".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), fromfile=str(path), tofile=str(path))), end="")
    if not args.apply:
        print("\nPreview only. Run with sudo and add --apply to apply these changes.")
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
