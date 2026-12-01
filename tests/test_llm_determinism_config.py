# -*- coding: utf-8 -*-
"""
test_llm_determinism_config.py
================================
A regression for the AES pipeline's non-determinism fix: confirms BOTH Ollama
calls (step02_feedback_generation.py::call_llm_ollama and
step03_claim_extraction.py::call_llm_ollama) PASS temperature=0 + a fixed seed
in the request -- no real Ollama needs to run, it just mocks _client.chat() and
checks the kwargs it receives.

Background: before the fix, temperature=0.3 (step02) and 0.7 (step03), with no
seed -- measured to make SC2/SC3/the total score swing heavily between runs on
the SAME essay + the SAME criterion (see the investigation report + the fix
report, and aes_current_state.md section "Contradictory comments..."). This test
locks in the right configuration, preventing a regression if someone later
changes the temperature back / drops the seed by accident.

USAGE:
    python test_llm_determinism_config.py
"""


def _with_patched_attr(obj, name, value):
    class _Ctx:
        def __enter__(self):
            self.old = getattr(obj, name)
            setattr(obj, name, value)
            return self

        def __exit__(self, *exc):
            setattr(obj, name, self.old)
            return False

    return _Ctx()


def test_feedback_generation_uses_temperature_0_and_fixed_seed():
    import step02_feedback_generation as step02

    captured = {}

    def _fake_chat(model, messages, options):
        captured["model"] = model
        captured["options"] = options
        return {"message": {"content": "fake feedback"}}

    with _with_patched_attr(step02._client, "chat", _fake_chat):
        result = step02.call_llm_ollama("some prompt")

    assert result == "fake feedback"
    assert captured["options"]["temperature"] == 0, (
        f"Expected temperature=0, got {captured['options'].get('temperature')!r} -- "
        "this was 0.3 before the non-determinism fix."
    )
    assert "seed" in captured["options"], "Expected a fixed 'seed' option to be passed -- was missing before the fix."
    assert captured["options"]["seed"] == step02.OLLAMA_SEED
    print(f"test_feedback_generation_uses_temperature_0_and_fixed_seed -- passed "
          f"(temperature=0, seed={captured['options']['seed']})")


def test_claim_extraction_uses_temperature_0_and_fixed_seed():
    import step03_claim_extraction as step03

    captured = {}

    def _fake_chat(model, messages, options):
        captured["model"] = model
        captured["options"] = options
        return {"message": {"content": '["fake claim"]'}}

    with _with_patched_attr(step03._client, "chat", _fake_chat):
        result = step03.call_llm_ollama("some prompt")

    assert result == '["fake claim"]'
    assert captured["options"]["temperature"] == 0, (
        f"Expected temperature=0, got {captured['options'].get('temperature')!r} -- "
        "this was 0.7 before the non-determinism fix (with a comment that "
        "incorrectly claimed it was already 'deterministic')."
    )
    assert "seed" in captured["options"], "Expected a fixed 'seed' option to be passed -- was missing before the fix."
    assert captured["options"]["seed"] == step03.OLLAMA_SEED
    print(f"test_claim_extraction_uses_temperature_0_and_fixed_seed -- passed "
          f"(temperature=0, seed={captured['options']['seed']})")


def test_both_steps_use_the_same_seed():
    """Not technically required (2 different seeds could both still be
    deterministic), but using one shared value makes cross-checking/debugging
    easier -- see the comment in both files."""
    import step02_feedback_generation as step02
    import step03_claim_extraction as step03

    assert step02.OLLAMA_SEED == step03.OLLAMA_SEED, (
        f"step02 uses seed={step02.OLLAMA_SEED} but step03 uses seed={step03.OLLAMA_SEED} "
        "-- expected the same fixed value in both."
    )
    print(f"test_both_steps_use_the_same_seed -- passed (seed={step02.OLLAMA_SEED})")


if __name__ == "__main__":
    test_feedback_generation_uses_temperature_0_and_fixed_seed()
    test_claim_extraction_uses_temperature_0_and_fixed_seed()
    test_both_steps_use_the_same_seed()
    print("\nAll test_llm_determinism_config.py tests passed.")
