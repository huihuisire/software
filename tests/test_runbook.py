from infra.runbook import TARGET, render


def test_operating_instructions_match_interfaces():
    assert render() == TARGET.read_text("utf8")
