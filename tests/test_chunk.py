from typing import Any

from faunagraph.ingest.chunk import MAX_CHARS, split_article


def section(name: str, *parts: dict[str, Any]) -> dict[str, Any]:
    return {"type": "section", "name": name, "has_parts": list(parts)}


def paragraph(text: str) -> dict[str, Any]:
    return {"type": "paragraph", "value": text}


def test_nested_sections_keep_their_path_and_are_not_repeated() -> None:
    inner = "Carter Burwell wrote the music for the film in the spring of that year."
    outer = "Filming began in the autumn and lasted for a little over seven weeks."
    result = split_article(
        "Q1",
        "An Animal",
        [section("Production", paragraph(outer), section("Music", paragraph(inner)))],
    )
    assert [(p.section, p.text) for p in result] == [
        ("Production", outer),
        ("Production > Music", inner),
    ]


def test_long_text_is_split_without_losing_words() -> None:
    text = " ".join(f"This is sentence number {i} of the plot." for i in range(200))
    result = split_article("Q1", "A Film", [section("Plot", paragraph(text))])
    assert all(len(p.text) <= MAX_CHARS for p in result)
    assert " ".join(p.text for p in result) == text


def test_lists_are_kept_and_reference_sections_are_dropped() -> None:
    items = [{"type": "list_item", "value": f"Actor {i} as Character {i}"} for i in range(5)]
    result = split_article(
        "Q1",
        "A Film",
        [
            section("Cast", {"type": "list", "has_parts": items}),
            section("References", paragraph("A long reference entry. " * 10)),
        ],
    )
    assert [p.section for p in result] == ["Cast"]
    assert "Actor 4 as Character 4" in result[0].text
