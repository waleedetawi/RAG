# FaunaGraph plan

**Goal:** answer questions about any animal from a database on one laptop, and let anyone check that the answer came from there.

Status: every phase is built. Indexing the rest of the text is still running, and the search speed test will be repeated at full size.

## What it must do

| Question | What the answer needs |
|---|---|
| "What types of ants are there?" | Every match, with exact totals |
| "Tell me about the bullet ant" | One animal: description, group, places, food, photo |
| "Which cats are endangered?" | A group with a filter |
| "Which animal can survive being frozen?" | An animal found from a description |
| "How are whales and hippos related?" | A place in the family tree |
| "What do unicorns eat?" | An honest refusal |

## Limits it was built within

- **Money:** $4 of OpenAI credit in total. Spending is capped at $0.50 a day and $3.80 overall, and checked before each call.
- **Computer:** a laptop with 16 GB of memory and no graphics card.
- **Data:** only sources whose licence allows a public project.

## Data

| Source | Gives | Licence |
|---|---|---|
| [Catalogue of Life](https://www.catalogueoflife.org/) | Family tree, species, places, food | CC BY 4.0 |
| [Wikidata](https://www.wikidata.org/) | Conservation status, breeds, photo names, links between sources | CC0 |
| [Wikipedia](https://en.wikipedia.org/) | Descriptions | CC BY-SA 4.0 |

![Data pipeline](docs/diagrams/ingestion.svg)

## Architecture

![Architecture](docs/diagrams/architecture.svg)

| Part | Choice |
|---|---|
| Family tree | Neo4j, with every group stored as a range of numbers |
| Text search | Qdrant: HNSW vectors plus keywords, then a reranker |
| Orchestrator | LangGraph, with four LangChain tools |
| Model | gpt-6-luna, at most three calls per question |
| Embeddings and reranking | Small models on the CPU, free |
| API and web app | FastAPI, React, Tailwind, Radix |

[Why these choices](docs/decisions.md) · [One question, step by step](docs/diagrams/question.svg) · [Family tree model](docs/diagrams/knowledge-graph.svg)

## Phases

| Phase | Done when | Result |
|---|---|---|
| 1. Data | The three sources form one tree that passes every rule | 1,490,877 living species, 372,900 articles |
| 2. Family tree | Everyday names reach the right animal | 31 names and 14 group memberships checked by hand |
| 3. Text search | An animal can be found from a description | 24 of 24 in the first 10 |
| 4. Orchestrator | Lists, facts, comparisons and descriptions all work, in three calls or fewer | Works with the real model |
| 5. Proof | Hiding the records removes the answer, and an invented animal can be asked about | Both work in the app |
| 6. Web app | Clear on phone and desktop, usable by keyboard | Checked in the browser |
| 7. Evaluation | Compared with the model alone and with plain text search | 93%, against 51% and 49% |
| 8. Release | A newcomer can run it from the README | Tested from a clean copy, 9 minutes to load |

## Next

- Finish the index, then repeat the speed test and the evaluation at full size.
- Add everyday words that still lead to an unexpected group.
- Fill gaps in places and conservation status, if a source with a suitable licence appears.
