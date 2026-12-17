"""A Pioneer card has to fit in the post that is written from it.

2026-12-15: the 19:00 run drew haartsen-bluetooth (detail 288 chars) and four
models in a row failed to write a post from it: five drafts were over 300
characters, the rest failed grounding or the copy guard, and the run ended
without posting. The post is the prose plus a blank line plus the card's link,
and Bluesky counts the link, so a card only fits when its detail is no longer
than what is left after the link. Fifteen of 88 cards were over that line.
"""
import pytest

from src.config import MAX_POST_LENGTH_BSKY, PIONEER_EVENTS_DATED, PIONEER_FACTS_UNDATED

_CARDS = list(PIONEER_EVENTS_DATED) + list(PIONEER_FACTS_UNDATED)
_BLANK_LINE = 2  # "\n\n" before the link; the writer may use one newline, never more

# Already posted and never drawn again (#320), so trimming it would change
# nothing. Add a card here only for that reason, never to get past this test.
_ALREADY_POSTED = {"thompson-trusting-trust"}


def _budget(card) -> int:
    link = card.get("link") or ""
    return MAX_POST_LENGTH_BSKY - (_BLANK_LINE + len(link) if link else 0)


@pytest.mark.parametrize("card", _CARDS, ids=lambda c: str(c["id"]))
def test_card_detail_fits_in_one_bluesky_post_with_its_link(card):
    if card["id"] in _ALREADY_POSTED:
        pytest.skip("already posted; never drawn again")
    assert len(str(card["detail"])) <= _budget(card), (
        f"{card['id']}: detail is {len(str(card['detail']))} chars, the post has "
        f"{_budget(card)} for prose once the link is counted. Cut the detail."
    )
