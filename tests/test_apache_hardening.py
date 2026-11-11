from pathlib import Path
import runpy

import pytest


def plan():
    script = Path(__file__).resolve().parents[1] / "scripts/harden_apache.py"
    return runpy.run_path(str(script))["proposed_changes"]


def test_apache_patch_is_idempotent_and_preserves_tls_settings(tmp_path):
    (tmp_path / "000-default.conf").write_text("<VirtualHost *:80>\n    DocumentRoot /var/www/html\n</VirtualHost>\n")
    (tmp_path / "workspace.example.org.conf").write_text('''<VirtualHost *:443>
    ServerName workspace.example.org
    SSLCertificateFile /institution/managed/certificate.pem
    SSLCertificateKeyFile /institution/managed/private-key.pem
    ProxyPass / http://127.0.0.1:8005/
</VirtualHost>
''')
    changes = plan()(tmp_path)
    assert len(changes) == 2
    for path, (_, new) in changes.items():
        path.write_text(new)
    assert plan()(tmp_path) == {}
    https = (tmp_path / "workspace.example.org.conf").read_text()
    assert "SSLCertificateKeyFile /institution/managed/private-key.pem" in https
    assert "RequestHeader unset X-Forwarded-For" in https
    assert "LimitRequestBody 2097152" in https


def test_apache_patch_refuses_unexpected_configuration(tmp_path):
    (tmp_path / "000-default.conf").write_text("DocumentRoot /other-application\n")
    with pytest.raises(ValueError):
        plan()(tmp_path)
