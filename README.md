# FaunaGraph

[![CI](https://github.com/waleedetawi/RAG/actions/workflows/ci.yml/badge.svg)](https://github.com/waleedetawi/RAG/actions/workflows/ci.yml)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-0086a0)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-0086a0)

**A RAG system that answers questions about any animal from two databases on your own computer, and lets you prove that it did.**

![FaunaGraph answers "What types of ants are there?" with the full list beside the records it used](docs/images/answer.png)

| 1,490,877 | 372,900 | 93% | $0.0002 | 1 laptop |
|:---:|:---:|:---:|:---:|:---:|
| living species | Wikipedia articles | correct answers | per question | no graphics card |

**Contents:** [Proof](#is-the-answer-really-from-the-database) · [Results](#does-it-work) · [How it works](#how-it-works) · [Search](#inside-the-search) · [Data](#inside-the-data) · [Run it](#run-it) · [Limits](#limits)

## What you can ask

| Question | Why ordinary RAG struggles |
|---|---|
| What types of ants are there? | The answer is a complete list of 14,438, not a few passages |
| Which cats are endangered? | It needs an exact filter, not similar text |
| Which animal can survive being frozen? | The animal is described but never named |
| How are whales and hippos related? | The answer is a place in the family tree |
| What do wild unicorns eat? | The right answer is to refuse |

FaunaGraph sends each question to the right tool: a **family tree** in Neo4j for lists, counts and relationships, and a **vector index** in Qdrant for anything written in words.

![Whales and hippos drawn from the smallest group that holds both, with the records used](docs/images/related.png)

## Is the answer really from the database?

A language model already knows a lot about animals, so a citation alone proves little. FaunaGraph gives you three ways to test it.

**1. Read the record.** Every claim has a number. Open it to see the stored text, its database ID and the start of its vector.

**2. Hide the records and ask again.** The same question is asked again, but both searches leave those records out. Here, the ants are hidden:

![With the ant records hidden, the app says it cannot answer](docs/images/hide-test.png)

**3. Invent an animal.** Nobody has ever written about a teacup marmot-owl, so a right answer can only come from here:

![The app answers correctly about an invented animal, from two records written by the user](docs/images/invented.png)

The OpenAI model writes the sentences, so the question and the chosen records are sent to it. It has no web search and is told to use nothing else.

## Does it work?

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/outcome-dark.svg"><img src="docs/plots/outcome-light.svg" alt="Right answers out of 127 questions: AI model alone 51%, vector search 43%, hybrid search 49%, FaunaGraph 93%. Wrong answers: 30%, 10%, 9% and 1%"></picture>

127 questions with known answers, asked in four setups. All use the same model, and the three that search use the same writing instructions.

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/categories-dark.svg"><img src="docs/plots/categories-light.svg" alt="Correct answers by kind of question. FaunaGraph gets 100% on counting species and 93% on filtering a group, where the others get 4% or less. On details in the text it gets 90%, against 95% for text search"></picture>

<p>
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/fame-dark.svg"><img src="docs/plots/fame-light.svg" alt="Correct answers for well-known and little-known animals. The AI model alone falls from 40% to 15%. FaunaGraph goes from 94% to 90%" width="49%"></picture>
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/seconds-dark.svg"><img src="docs/plots/seconds-light.svg" alt="Median answer time: AI model alone 1.4 seconds, vector search 1.5, hybrid search 3.0, FaunaGraph 4.9" width="49%"></picture>
</p>

<details>
<summary><b>The full table</b></summary>

| Questions | Model alone | Vector search | Hybrid search and reranker | FaunaGraph agent |
|---|---:|---:|---:|---:|
| Count species (24) | 4% | 4% | 4% | 100% |
| Filter a group (15) | 0% | 0% | 0% | 93% |
| How two are related (24) | 46% | 0% | 4% | 79% |
| Description to animal (24) | 54% | 62% | 92% | 96% |
| Detail in the text (20) | 100% | 95% | 95% | 90% |
| No answer (20) | 100% | 95% | 95% | 100% |
| *Well-known animals (48)* | 40% | 17% | 27% | 94% |
| *Lesser-known animals (39)* | 15% | 21% | 28% | 90% |
| **All (127)** | **51%** | **43%** | **49%** | **93%** |
| Wrong or incomplete answer given | 30% | 10% | 9% | 1% |
| Answers with every line cited | none | 98% | 100% | 100% |
| Median time | 1.4 s | 1.5 s | 3.0 s | 4.9 s |
| Mean cost | $0.00003 | $0.00022 | $0.00022 | $0.00023 |

</details>

**How this was measured.** These are the results of the first run, with 55,750 of the 906,723 passages indexed, best-known animals first. Two of the nine misses, about archerfish and bombardier beetles, ask about articles that were not indexed yet. Reading the other misses led to two fixes, for choosing the comparison tool and for the wording of lists, and the numbers above are from before them. An answer is right if it contains the exact name or number, with no AI judge.

**What favours FaunaGraph.** The answers to the first three kinds of question come from the same tree it searches, and an exact count is something the other setups could hardly get right. The other three kinds start from Wikipedia text or were written by hand. Every question and answer is in [eval/](eval/).

## How it works

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/diagrams/orchestrator-dark.svg"><img src="docs/diagrams/orchestrator.svg" alt="LangGraph orchestrator"></picture>

A LangGraph orchestrator plans the search, runs LangChain tools side by side, and checks the result before anyone sees it.

- **Four tools:** list a group, look up facts, compare two animals, and search the text.
- **At most three model calls per question.** One plans, one writes, and one can rewrite if a citation fails.
- **The model never writes a database query.** It picks a tool and fills in typed values.
- **Lists are complete.** The model summarises them, and the page reads the full list straight from the database.
- **It refuses when the evidence is weak,** after one wider search.
- **Spending is reserved before each call,** so parallel calls cannot pass the limit together.

| Part | Built with |
|---|---|
| Orchestrator and tools | LangGraph, LangChain, gpt-6-luna |
| Family tree | Neo4j, with every group stored as one range of numbers |
| Text search | Qdrant: HNSW vectors and BM25 keywords, then a cross-encoder reranker |
| Local models | bge-small-en-v1.5 and ms-marco-MiniLM-L-6-v2, on the CPU |
| API and web app | FastAPI with streaming, React, TypeScript, Tailwind, Radix |
| Data pipeline | DuckDB, Parquet |
| Quality | pytest, Vitest, mypy strict, Ruff, GitHub Actions |

<details>
<summary><b>One question, step by step</b></summary>

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/diagrams/question-dark.svg"><img src="docs/diagrams/question.svg" alt="One question through FaunaGraph"></picture>

</details>

<details>
<summary><b>System architecture</b></summary>

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/diagrams/architecture-dark.svg"><img src="docs/diagrams/architecture.svg" alt="System architecture"></picture>

</details>

[Why it was built this way](docs/decisions.md) · [The plan](PLAN.md)

## Inside the search

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/meaning-dark.svg"><img src="docs/plots/meaning-light.svg" alt="Eight small maps of 3,830 animals placed by the meaning of their text. Birds, mammals and fish each form their own cluster"></picture>

Every animal's text becomes a list of 384 numbers. Flattened to two dimensions, birds land near birds and fish near fish, although nobody gave the search their groups. It only read the text.

<p>
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/ranks-dark.svg"><img src="docs/plots/ranks-light.svg" alt="How often the right animal is found. First result: vectors 46%, keywords 92%, both 79%, both then reranked 92%. In the first ten: 75%, 100%, 100%, 100%" width="49%"></picture>
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/lengths-dark.svg"><img src="docs/plots/lengths-light.svg" alt="58% of animal articles are a single passage long. Few have more than ten" width="49%"></picture>
</p>

The descriptions in this test were made from the articles, so they share words with them. That helps keywords. Real questions use other words more often, which is why both are kept.

### Searching without comparing every vector

Qdrant links similar passages into a graph and walks it, instead of scoring them all. An earlier version of this project held 2 million passages about films, and that is where these two were measured.

<p>
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/speed-dark.svg"><img src="docs/plots/speed-light.svg" alt="Median search time. 162,000 passages: full scan 9.0 ms, vector graph 3.7 ms. 2 million passages: full scan 56.0 ms, vector graph 9.3 ms" width="49%"></picture>
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/width-dark.svg"><img src="docs/plots/width-light.svg" alt="Share of the true best ten found, by search width. At 2 million passages the usual width of 128 finds 89.6%. The width of 512 used here finds 97.2%" width="49%"></picture>
</p>

The usual search width looked fine on the small index and missed 1 in 10 of the best results on the large one. Nothing failed and no error appeared. Only measuring it again at full size showed it.

### Where the time goes

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/steps-dark.svg"><img src="docs/plots/steps-light.svg" alt="Time of nine recorded answers, split into planning, searching and writing. Lists are searched in about half a second or less. Questions about text take one to three seconds to search"></picture>

## Inside the data

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/treemap-dark.svg"><img src="docs/plots/treemap-light.svg" alt="Living species by group. Insects are two thirds: beetles 331,983, flies 175,891, butterflies and moths 169,636, ants, bees and wasps 130,750. All mammals together are 6,351"></picture>

Three sources are joined into one tree. The **Catalogue of Life** gives the species, **Wikidata** the conservation status, breeds and photos, and **Wikipedia** the descriptions.

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/diagrams/ingestion-dark.svg"><img src="docs/diagrams/ingestion.svg" alt="Data pipeline"></picture>

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/matching-dark.svg"><img src="docs/plots/matching-light.svg" alt="How 1.9 million Wikidata entries found their animal: recorded ID 1,233,576, same name and rank 524,660, an older name 111,901, other Latin ending 10,269, same name only 3,654. 4,474 were rejected for being in the wrong group"></picture>

### What real data did to the first version

| What went wrong | Why | What fixed it |
|---|---|---|
| "Horse" was a sea creature | Two sources use the ID `Q726` for different animals | IDs carry the name of their source |
| "Bee" was a moth | *Anthophila* is the name of the bees and of a genus of moths | A match by name must be in the right order or class |
| The house mouse was missing from the lists | One source writes *Mus (Mus) musculus* | Names are compared without the middle part |
| "Platypus" was a beetle | Hundreds of beetles are called *Platypus* something | Whole names come first, then the best known |
| The silkworm was called "Don Hugo" | Someone wrote a joke name on Wikidata | A common name must appear in the animal's own article |
| "Types of fish" found no species | Science has no single group called fish | Everyday groups join several scientific ones |

Each of these has a test, so it cannot come back unnoticed.

### Gaps in the data

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/coverage-dark.svg"><img src="docs/plots/coverage-light.svg" alt="Share of species with an article, photo, conservation status and place. Birds have 93% or more on all four. Beetles have an article for 13% and a status for under 1%"></picture>

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/status-dark.svg"><img src="docs/plots/status-light.svg" alt="Share of species that are threatened: amphibians 41%, mammals 27%, reptiles 21%, fish 17%, birds 11%"></picture>

<p>
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/places-dark.svg"><img src="docs/plots/places-light.svg" alt="Countries with the most recorded species: Brazil 33,173, Australia 31,394, China 30,799, United States 22,212, Indonesia 19,389" width="49%"></picture>
  <picture><source media="(prefers-color-scheme: dark)" srcset="docs/plots/ants-dark.svg"><img src="docs/plots/ants-light.svg" alt="The 14,438 living ant species by subfamily: Myrmicinae 7,268, Formicinae 3,322, Ponerinae 1,293, Dorylinae 778, Dolichoderinae 726" width="49%"></picture>
</p>

A country's number says as much about who has looked there as about its wildlife.

## Run it

You need [uv](https://docs.astral.sh/uv/), Docker, Node 22 and an OpenAI key. The repository includes a small slice of the real data, so you can skip the long build.

1. Get the code:

   ```sh
   git clone https://github.com/waleedetawi/RAG.git
   cd RAG
   ```

2. Copy `.env.example` to `.env`. Choose a Neo4j password and add your OpenAI key.
3. Start the databases and load the sample:

   ```sh
   docker compose up -d --wait
   uv run faunagraph load-sample
   ```

4. Build the web app and start it:

   ```sh
   npm --prefix web ci
   npm --prefix web run build
   uv run faunagraph serve
   ```

5. Open http://localhost:8000.

The sample has every ant, cat, dog, whale, bear, penguin and pangolin, the best-known other animals, and 700 articles, cut to their first 20 passages. Loading it took 9 minutes here and costs nothing. Totals such as "all insects" are smaller than in the full database.

<details>
<summary><b>Build the full dataset</b></summary>

`ingest` and `index` save as they go, so you can stop them and continue later. All of it is free.

| Command | What it does | Measured here |
|---|---|---|
| `uv run faunagraph ingest` | Downloads the three sources and joins them | About 1.5 hours, mostly downloads (1 GB from the Catalogue of Life) |
| `uv run faunagraph graph` | Loads the family tree into Neo4j | 6 to 9 minutes |
| `uv run faunagraph index` | Embeds the text, best-known animals first | About 28 passages per second, so about 9 hours for everything |

</details>

<details>
<summary><b>Other commands</b></summary>

| Command | What it does | Paid |
|---|---|---|
| `uv run faunagraph ask "..."` | Answers one question in the terminal | Yes |
| `uv run faunagraph evaluate` | Repeats the comparison above. Delete `eval/answers.json` first to ask everything again | Yes |
| `uv run faunagraph bench-search` | Repeats the vector search test | No |
| `uv run faunagraph record` | Records answers for the replay demo | Yes |
| `uv run faunagraph spend` | Shows spending against the limits | No |
| `uv run faunagraph doctor` | Checks the databases and the key | No |
| `uv run --group plots python scripts/draw_plots.py` | Redraws the plots on this page | No |

</details>

<details>
<summary><b>Tests</b></summary>

```sh
uv run pytest                    # Free, no services needed
uv run pytest -m integration     # Needs the full databases
uv run pytest -m paid            # Prompt injection against the real model, under $0.01
npm --prefix web test
```

</details>

<details>
<summary><b>What is where</b></summary>

```text
src/faunagraph/
  ingest/      downloads the three sources and joins them into one tree
  graph/       loads and reads the family tree
  vectors/     embeds, indexes and searches the text
  tools/       the four LangChain tools
  agent/       the LangGraph orchestrator and the citation check
  llm/         the OpenAI client and the spending guard
  evaluate/    the questions, the four setups and the search test
  api/         the web API
web/           the React app
tests/         unit, database and prompt-injection tests
eval/          every question, answer and result
sample/        the small dataset
docs/          diagrams, plots and decisions
```

</details>

## Limits

- **The totals are what the Catalogue of Life lists.** Scientists disagree about some species, and new ones are described every day.
- **Status and places are incomplete.** The chart above shows how much. A filtered list shows what is recorded, not everything that is true.
- **The three sources disagree.** The Catalogue of Life keeps whales outside the even-toed mammals, while Wikipedia says hippos are their closest relatives. Answers can show both.
- **A source can be wrong.** FaunaGraph shows its sources so you can check, but it cannot tell that a source is mistaken.
- **Citations are checked by rules.** They confirm that each claim points to a real record and that years match. They do not prove that the record says exactly what the sentence says.
- **Hiding records is not perfect proof.** If other records mention the same thing, the app may still answer from those, and it says so.

## Data and licences

- Code: [MIT](LICENSE).
- Species, places and food: [Catalogue of Life](https://www.catalogueoflife.org/) 2026 Base, [doi:10.48580/dgzzv](https://doi.org/10.48580/dgzzv), under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). It was joined with the other sources, and some place names were simplified.
- Text in `sample/`, `eval/` and `web/public/recordings.json`: [Wikipedia](https://en.wikipedia.org/) contributors, under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). It was split into passages, and each one keeps its article's address.
- Status, breeds and photo names: [Wikidata](https://www.wikidata.org/), under CC0.
- Photos are not stored here. They load from [Wikimedia Commons](https://commons.wikimedia.org/), and each animal's page links to the photo's own licence. The ones in the screenshot are [credited here](docs/images/credits.md).
