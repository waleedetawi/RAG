"""The common shape of everything a tool can return."""

from typing import Any, Literal, TypedDict

Kind = Literal["passage", "facts", "list", "relation"]


class Source(TypedDict):
    title: str
    url: str


class Evidence(TypedDict):
    """One numbered piece of evidence. `text` is exactly what the model gets to read."""

    kind: Kind
    title: str
    text: str
    sources: list[Source]
    ids: list[str]  # The animals this is about.
    record: str | None  # The stored passage it came from.
    data: dict[str, Any]  # What the page needs to show the full list or animal.
    score: float


def tree_source(animal_id: str, name: str, source: str | None = None) -> Source:
    if source == "You":
        return {"title": f"{name} (added by you)", "url": ""}
    if animal_id.startswith("Q"):
        return {
            "title": f"{name} (Wikidata)",
            "url": f"https://www.wikidata.org/wiki/{animal_id}",
        }
    return {
        "title": f"{name} (Catalogue of Life)",
        "url": f"https://www.catalogueoflife.org/data/taxon/{animal_id}",
    }
