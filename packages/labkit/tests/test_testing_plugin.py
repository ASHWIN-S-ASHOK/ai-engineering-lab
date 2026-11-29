"""The hermetic-env plugin must strip provider variables but leave unrelated ones alone."""

import os

from labkit.testing import scrubbed_keys


def test_provider_variables_are_scrubbed_before_each_test() -> None:
    # The autouse fixture already ran for this test.
    assert not [k for k in os.environ if k.startswith(("ANTHROPIC_", "OPENAI_", "GEMINI_"))]


def test_scrub_selection_is_prefix_based_and_case_insensitive() -> None:
    env = {
        "ANTHROPIC_BASE_URL": "x",
        "openai_api_key": "x",
        "LLM_PROVIDER": "x",
        "HTTPS_PROXY": "keep",
        "PATH": "keep",
    }
    assert sorted(scrubbed_keys(env)) == ["ANTHROPIC_BASE_URL", "LLM_PROVIDER", "openai_api_key"]
