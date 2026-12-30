"""Static security hygiene, OT read-only, compliance-doc, and backup-CLI tests."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_SRC = REPO_ROOT / "backend" / "src"
FRONTEND_SRC = REPO_ROOT / "frontend" / "src"
COMPLIANCE_DIR = REPO_ROOT / "docs" / "compliance"
DRILL_SCRIPT = REPO_ROOT / "scripts" / "backup_restore_drill.py"

_PRIVATE_KEY_MARKER = "-----BEGIN " + "PRIVATE KEY-----"
_FORBIDDEN_PLC_MODULES = ("pymodbus", "asyncua", "opcua", "paho.mqtt", "snap7")
_HARDCODED_CRED_RE = re.compile(r"postgresql(?:\+\w+)?://[^:\s]+:[^@\s$\{]+@")


def test_no_secrets_private_keys_or_plc_write_libraries_in_source() -> None:
    files_to_scan = [
        *BACKEND_SRC.rglob("*.py"),
        *(REPO_ROOT / "backend" / "alembic").rglob("*.py"),
        REPO_ROOT / "backend" / "alembic.ini",
        REPO_ROOT / "docker-compose.yml",
        REPO_ROOT / "deploy" / "docker-compose.prod.yml",
        *(REPO_ROOT / "scripts").rglob("*.py"),
    ]
    for path in files_to_scan:
        content = path.read_text(encoding="utf-8")
        assert _PRIVATE_KEY_MARKER not in content, f"Private key marker found in {path}"
        assert not _HARDCODED_CRED_RE.search(content), f"Hardcoded DB URI found in {path}"

    for py_file in BACKEND_SRC.rglob("*.py"):
        content = py_file.read_text(encoding="utf-8")
        for mod in _FORBIDDEN_PLC_MODULES:
            assert mod not in content, f"Unexpected OT/PLC control module {mod} in {py_file}"


def test_frontend_never_stores_tokens_in_web_storage() -> None:
    for ts_file in [*FRONTEND_SRC.rglob("*.ts"), *FRONTEND_SRC.rglob("*.tsx")]:
        text = ts_file.read_text(encoding="utf-8")
        assert "localStorage" not in text, f"localStorage used in {ts_file}"
        assert "sessionStorage" not in text, f"sessionStorage used in {ts_file}"


def test_compliance_documentation_suite_present_and_non_empty() -> None:
    expected = (
        "KVKK_PRIVACY_AND_RETENTION.md",
        "PILOT_DATA_PROCESSING_AGREEMENT_TEMPLATE.md",
        "BACKUP_RESTORE_AND_INCIDENT_RUNBOOK.md",
        "PILOT_READINESS_CHECKLIST.md",
        "PILOT_UAT_AND_TRAINING_GUIDE.md",
    )
    for filename in expected:
        doc = COMPLIANCE_DIR / filename
        assert doc.is_file(), f"Missing compliance doc: {doc}"
        assert len(doc.read_text(encoding="utf-8").strip()) > 200


def test_backup_drill_identifier_validator_blocks_injection() -> None:
    spec = importlib.util.spec_from_file_location("backup_restore_drill", DRILL_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["backup_restore_drill"] = module
    spec.loader.exec_module(module)

    assert module.validate_pg_identifier("carpet_test", "db") == "carpet_test"
    assert module.validate_pg_identifier("app_1", "user") == "app_1"

    for unsafe in ("", "db; DROP TABLE users;", "../evil", "db name", "db-prod", "a" * 64):
        with pytest.raises(ValueError):
            module.validate_pg_identifier(unsafe, "db")


def test_backup_drill_never_drops_existing_target(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = importlib.util.spec_from_file_location("backup_restore_drill_guard", DRILL_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["backup_restore_drill_guard"] = module
    spec.loader.exec_module(module)
    commands: list[list[str]] = []

    def run(_self: object, _binary: str, args: list[str], **_kwargs: object) -> bytes:
        commands.append(args)
        return b"1\n"

    monkeypatch.setattr(module.PgTarget, "run", run)
    with pytest.raises(ValueError, match="already exists"):
        module.run_backup_restore_drill(
            target=module.PgTarget(user="ci_app"), source_db="src", restore_db="existing",
        )
    assert len(commands) == 1
    assert "SELECT" in commands[0][-1]
