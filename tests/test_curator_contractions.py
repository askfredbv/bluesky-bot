"""Register A has no contractions in the Curator's post (#332).

The rule lived in the prompt only. Eight of the twenty mornings after the 2026-11-20
voice audit published one ("a blocked one won't come back on its own", 9 Dec).
"""
import pytest

from src import agents
from src.config import Mode

_ITEMS = [{"title": "Patch Tuesday", "description": "d", "link": "https://example.com/a"}]
_CLEAN = "The number is 1,326 fixes, but the Exchange detail matters more. A blocked mitigation will not come back."
_SLIP = "The number is 1,326 fixes, but the Exchange detail matters more. A blocked mitigation won't come back."


@pytest.mark.parametrize("post", [
    "The summary doesn't say what changed.",
    "A blocked one won\u2019t come back on its own.",
    "That's an unaudited vendor number.",
    "I'd read this first.",
    "Let's wait for the details.",
    "They've shipped it twice.",
    "It would've been faster.",
    "How's that a fix?",
    "Where's the benchmark?",
    "Nobody could've known.",
])
def test_a_contraction_in_the_posts_own_voice_is_rejected(post):
    with pytest.raises(ValueError, match="no contractions"):
        agents._reject_contractions([post])


@pytest.mark.parametrize("post", [
    "Microsoft's patch is out and Exchange's mitigation is back.",
    "It is done. You are fine. They have shipped it.",
    'The vendor wrote "we don\'t know yet" and left the date open.',
    "The vendor wrote \u201cwe don\u2019t know yet\u201d and left the date open.",
])
def test_possessives_and_quoted_source_lines_pass(post):
    agents._reject_contractions([post])


def test_the_message_names_the_word_the_next_draft_must_change():
    with pytest.raises(ValueError, match='"won\'t"'):
        agents._reject_contractions([_SLIP])


def test_every_contraction_in_the_thread_is_named_in_one_message():
    with pytest.raises(ValueError) as exc:
        agents._reject_contractions(["It doesn't say.", "Nobody's sure, and it won't change."])
    message = str(exc.value)
    assert '"doesn\'t", "won\'t"' in message
    # "Nobody's" can be a possessive or "nobody is": not told apart without parsing, so not matched
    assert "Nobody" not in message


def _script(monkeypatch, *answers):
    tasks = []

    def fake(api_key, system_instr, task, model, anthropic_api_key=None):
        tasks.append(task)
        return answers[min(len(tasks), len(answers)) - 1]

    async def _no_sleep(*_a, **_k):
        return None

    monkeypatch.setattr(agents, "_sync_generate", fake)
    monkeypatch.setattr(agents.asyncio, "sleep", _no_sleep)
    return tasks


def _curator(post):
    return '{"url": "https://example.com/a", "posts": ["%s"]}' % post


@pytest.mark.asyncio
async def test_a_curator_draft_with_a_contraction_is_redrafted_and_told_which_word(monkeypatch):
    tasks = _script(monkeypatch, _curator(_SLIP), _curator(_CLEAN))
    posts, _topic, link = await agents.generate_content(
        "key", [], mode=Mode.CURATOR, news_items=_ITEMS, model_priority=["m"])
    assert posts == [_CLEAN]
    assert link == "https://example.com/a"
    assert len(tasks) == 2
    assert 'write "won\'t" out in full' in tasks[1]
    assert "YOUR PREVIOUS DRAFT WAS REJECTED" in tasks[1]


@pytest.mark.asyncio
async def test_a_curator_run_that_never_drops_the_contraction_posts_nothing(monkeypatch):
    _script(monkeypatch, _curator(_SLIP))
    posts, _topic, link = await agents.generate_content(
        "key", [], mode=Mode.CURATOR, news_items=_ITEMS, model_priority=["m"])
    assert posts == []
    assert link is None


@pytest.mark.asyncio
async def test_the_check_is_for_the_curator_only(monkeypatch):
    """Register B (Pioneer, social-shape Mentor) may keep its contractions."""
    _script(monkeypatch, '["Most CRM problems don\'t announce themselves. The data just drifts."]')
    posts, _topic, _link = await agents.generate_content(
        "key", [], mode=Mode.MENTOR, model_priority=["m"])
    assert posts == ["Most CRM problems don't announce themselves. The data just drifts."]


def test_the_audit_prompt_and_its_mirror_say_colons_not_em_dashes():
    """The audit prompt once told the auditor the voice uses em-dashes; the canon says
    colons and no em-dashes. Both copies must agree with it and with each other."""
    import pathlib
    import scripts.run_voice_audit as audit

    doc = pathlib.Path("docs/VOICE_AUDIT.md").read_text(encoding="utf-8")
    for text in (audit._VOICE_AUDIT_PROMPT, doc):
        flat = " ".join(text.split())
        assert "colons for clarification (NO em-dashes" in flat
        assert "em-dashes for clarification" not in flat
