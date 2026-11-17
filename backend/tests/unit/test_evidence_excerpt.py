"""Evidence excerpts start and end on word boundaries and always contain the match."""

from skillgap.market.statistics import excerpt_bounds


def _slice(text: str, surface: str, radius: int = 12):
    start_char = text.index(surface)
    end_char = start_char + len(surface)
    start, end = excerpt_bounds(text, start_char, end_char, radius)
    return text[start:end], start, end, start_char, end_char


def test_window_is_trimmed_so_no_word_is_cut_in_half():
    text = "We are hiring engineers who write production Python services for payments."
    excerpt, start, end, start_char, end_char = _slice(text, "Python", radius=10)
    # A raw 10-character window would read "roduction Python services f".
    assert excerpt == "Python services"
    assert start <= start_char and end_char <= end
    assert set(excerpt.split()) <= set(text.split())


def test_a_window_that_already_ends_at_a_boundary_is_kept_whole():
    text = "alpha beta gamma Python delta epsilon zeta"
    # radius reaches exactly the space before "beta" and the space after "delta".
    excerpt, *_ = _slice(text, "Python", radius=len("beta gamma "))
    assert excerpt.split()[0] == "beta" and "delta" in excerpt


def test_start_and_end_of_the_document_are_not_trimmed_away():
    text = "Python is required for this role"
    excerpt, start, end, *_ = _slice(text, "Python", radius=500)
    assert (start, end) == (0, len(text)) and excerpt == text


def test_a_very_long_token_next_to_the_match_falls_back_to_the_match_edges():
    text = "x" * 60 + "Python" + "y" * 60
    excerpt, start, end, start_char, end_char = _slice(text, "Python", radius=20)
    assert (start, end) == (start_char, end_char) and excerpt == "Python"


def test_the_match_is_never_lost_in_any_position():
    text = "Skills: Python, SQL; also Go and Rust. Experience with C++ and Java required."
    for surface in ["Python", "SQL", "Go", "Rust", "C++", "Java"]:
        excerpt, start, end, start_char, end_char = _slice(text, surface, radius=7)
        assert text[start_char:end_char] == surface
        assert start <= start_char and end_char <= end and surface in excerpt
