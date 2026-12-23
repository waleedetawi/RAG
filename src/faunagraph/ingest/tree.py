"""Turns parent links into one tree, numbered so that a whole group is one range.

Walking the tree gives every animal an `enter` and a `leave` number. Everything inside a group has
an `enter` between the group's two numbers, so "all species of ant" is a single indexed lookup
instead of thousands of steps.
"""

from collections import defaultdict, deque
from collections.abc import Container, Iterable, Mapping
from typing import NamedTuple


class Place(NamedTuple):
    parent: str | None
    enter: int
    leave: int
    depth: int
    species: int  # Living species inside, not counting the node itself.
    extinct_species: int


def choose_parents(
    root: str, links: Iterable[tuple[str, str]], popularity: Mapping[str, int]
) -> dict[str, str]:
    """One parent each. Sources disagree for a few animals, so the better-known parent wins."""
    options: dict[str, list[str]] = defaultdict(list)
    for child, parent in links:
        if child != root and child != parent:
            options[child].append(parent)
    for parents in options.values():
        parents.sort(key=lambda qid: (-popularity.get(qid, 0), qid))
    chosen = {child: parents[0] for child, parents in options.items()}
    reached = _reached(root, chosen)
    # A wrong link can form a loop that never reaches the root. Another parent may break it.
    changed = True
    while changed:
        changed = False
        for child in [c for c in chosen if c not in reached]:
            for parent in options[child]:
                if parent in reached:
                    chosen[child] = parent
                    changed = True
                    break
        if changed:
            reached = _reached(root, chosen)
    return {child: parent for child, parent in chosen.items() if child in reached}


def _children(chosen: Mapping[str, str]) -> dict[str, list[str]]:
    children: dict[str, list[str]] = defaultdict(list)
    for child, parent in chosen.items():
        children[parent].append(child)
    return children


def _reached(root: str, chosen: Mapping[str, str]) -> set[str]:
    children = _children(chosen)
    seen = {root}
    queue = deque([root])
    while queue:
        for child in children.get(queue.popleft(), ()):
            if child not in seen:
                seen.add(child)
                queue.append(child)
    return seen


def number(
    root: str, chosen: Mapping[str, str], living: Container[str], extinct: Container[str]
) -> dict[str, Place]:
    children = _children(chosen)
    for group in children.values():
        group.sort()
    order: list[tuple[str, int]] = []
    enter: dict[str, int] = {}
    leave: dict[str, int] = {}
    inside: dict[str, tuple[int, int]] = {}
    stack: list[tuple[str, int, bool]] = [(root, 0, False)]
    while stack:
        qid, depth, finished = stack.pop()
        if finished:
            leave[qid] = len(order) - 1
            alive = dead = 0
            for child in children.get(qid, ()):
                alive += inside[child][0] + (child in living)
                dead += inside[child][1] + (child in extinct)
            inside[qid] = (alive, dead)
            continue
        enter[qid] = len(order)
        order.append((qid, depth))
        stack.append((qid, depth, True))
        stack.extend((child, depth + 1, False) for child in reversed(children.get(qid, ())))
    return {
        qid: Place(chosen.get(qid), enter[qid], leave[qid], depth, *inside[qid])
        for qid, depth in order
    }
