"""Configuration validation must not approve or activate demo legal terms."""
import hashlib

from app.cli.debt_readiness import assess_configuration
from app.core.config import Settings


def test_demo_defaults_do_not_pass_production_readiness_or_enable_debt():
    config = Settings(_env_file=None)
    result = assess_configuration(config)
    assert not result["configuration_ready"]
    assert result["debt_settlement_enabled"] is False
    assert any("approval reference" in value for value in result["blockers"])
    assert any("SHA-256" in value for value in result["blockers"])


def test_readiness_checks_content_hash_and_single_worker_without_changing_flags():
    content = b"isolated test fixture only; not approved legal terms"
    config = Settings(_env_file=None, SECRET_KEY="isolated-test-secret", DEBUG=False,
        PURCHASE_TERMS_DOCUMENT_URL="https://example.invalid/terms/test-v1",
        PURCHASE_TERMS_VERSION="test-v1", PURCHASE_TERMS_DOCUMENT_SHA256=hashlib.sha256(content).hexdigest())
    assert not assess_configuration(config, approved_content=content)["configuration_ready"]
    assert not assess_configuration(config, approved_content=b"different", approval_reference="TEST-ONLY")["configuration_ready"]
    assert not assess_configuration(config, approved_content=content, approval_reference="TEST-ONLY", workers=2)["configuration_ready"]
    result = assess_configuration(config, approved_content=content, approval_reference="TEST-ONLY")
    assert result["configuration_ready"]
    assert not config.DEBT_SETTLEMENT_ENABLED
    assert result["additional_gates"]
