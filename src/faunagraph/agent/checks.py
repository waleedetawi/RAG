"""Checks that need no model."""

import re

from faunagraph.tools.evidence import Evidence

CITATION = re.compile(r"\[E(\d+)\]")
YEAR = re.compile(r"\b(1[89]\d\d|20\d\d)\b(?!s)")


# An answer may end by saying what the evidence lacks, which nothing can be cited for.
SAYS_MISSING = re.compile(r"\b(not|no|missing|lacks?|without|cannot|does|only)\b", re.I)


def _uncited_end(line: str) -> str:
    """Any claim after the last citation on a line."""
    rest = CITATION.split(line)[-1].strip(" .,;:")
    rest = re.sub(r"\[[^\]]*\]", "", rest).strip(" .,;:")
    return "" if len(rest.split()) < 3 or SAYS_MISSING.search(rest) else rest


def citation_problems(answer: str, evidence: list[Evidence], question: str) -> list[str]:
    """Why an answer cannot be trusted yet. An empty list means it passed."""
    if not answer.strip():
        return ["The answer is empty."]
    problems = []
    cited = {int(number) for number in CITATION.findall(answer)}
    unknown = sorted(number for number in cited if not 1 <= number <= len(evidence))
    if unknown:
        problems.append(f"These evidence numbers do not exist: {unknown}.")
    lines = [line.strip() for line in answer.splitlines() if line.strip()]
    for line in lines:
        is_intro = line.endswith(":") and len(lines) > 1
        if not is_intro and not CITATION.search(line):
            problems.append(f'This line has no citation: "{line[:80]}"')
        elif not is_intro and (rest := _uncited_end(line)):
            problems.append(f'This has no citation: "{rest[:80]}"')
    support = question + " ".join(
        f"{evidence[n - 1]['title']} {evidence[n - 1]['text']}" for n in cited - set(unknown)
    )
    missing = sorted(set(YEAR.findall(CITATION.sub("", answer))) - set(YEAR.findall(support)))
    if missing:
        problems.append(f"These years are not in the cited evidence: {', '.join(missing)}.")
    return problems
