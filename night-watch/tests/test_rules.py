"""Exercise the compiler boundary and ruleset activation without English parsing."""

from fastapi.testclient import TestClient

from app.main import create_app
from app.services.rule_engine import RuleEvaluation
from tests import ACK, event, ruleset, send, start


class FakeRules:
    def evaluate(self, event, context):
        return RuleEvaluation("DECLINE", ("ACCOUNT_TAKEOVER",), ("test-rule",))


class FakeCompiler:
    def __init__(self):
        self.calls = []

    def compile(self, rules):
        self.calls.append(rules)
        return FakeRules()


def test_injected_compiler_and_evaluation_metadata():
    compiler = FakeCompiler()
    with TestClient(create_app(compiler=compiler)) as client:
        payload = start(rules=ruleset(enabled=True))
        assert send(client, payload).json() == ACK
        result = send(client, event("TRANSFER")).json()
        assert result["decision"] == "DECLINE"
        assert result["matched_rules"] == ["test-rule"]
        assert result["reason_codes"] == ["ACCOUNT_TAKEOVER"]
        assert send(client, payload).json() == ACK
        assert len(compiler.calls) == 1
        assert compiler.calls[0].rules[0].text == "English rule"


def test_disabled_rules_allow_the_configured_default():
    rules = ruleset("DECLINE", enabled=True)
    rules["rules"][0]["enabled"] = False
    with TestClient(create_app()) as client:
        assert send(client, start(rules=rules)).json() == ACK
        assert send(client, event("TRANSFER")).json()["decision"] == "DECLINE"
