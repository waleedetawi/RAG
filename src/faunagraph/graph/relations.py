"""The names shared by the graph, the tools and the planner."""

from typing import Literal

# What a list can contain. "groups" are the parts directly inside, such as subfamilies of ants.
# "genera" is for groups known mostly from fossils, whose species the sources do not list.
Show = Literal["groups", "species", "breeds", "genera"]
Status = Literal[
    "extinct", "extinct in the wild", "critically endangered", "endangered", "vulnerable",
    "near threatened", "least concern", "threatened",
]  # fmt: skip
CountBy = Literal["group", "order", "family", "genus", "status", "place"]

# "Threatened" is the usual word for these three together.
THREATENED = ["critically endangered", "endangered", "vulnerable"]
THINGS = {"LIVES_IN": "Place", "HAS_HABITAT": "Habitat", "EATS": "Food"}
