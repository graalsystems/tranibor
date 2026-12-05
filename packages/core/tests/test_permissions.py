def test_a_model_rule_refuses_the_model_the_gateway_would_serve() -> None:
    from tranibor_contracts.permissions import Permissions as Rules
    from tranibor_core.permissions import Level, model_refusal

    levels = [Level("project", Rules(deny=["model(openai/*)"]))]
    assert "openai/gpt-5" in (model_refusal(levels, "openai/gpt-5") or "")
    assert model_refusal(levels, "anthropic/claude-sonnet-5") is None
    asked = [Level("agent", Rules(default="ask"))]
    assert model_refusal(asked, "openai/gpt-5") is not None
