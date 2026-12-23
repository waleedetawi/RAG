# Decisions

Short records of the choices that shaped FaunaGraph, and what each one costs.

## 1. Two databases instead of one

**Choice.** Neo4j holds the animal family tree. Qdrant holds Wikipedia passages in an HNSW vector graph. Both use the same animal IDs.

**Why.** They fail in different ways. Text search can find "an ant whose sting feels like a gunshot" but can never list all 14,438 ants. The tree lists every ant exactly and has no idea what a sting feels like.

**Cost.** Two databases to run and keep in step.

## 2. The Catalogue of Life is the main source

**Choice.** The tree and the species totals come from the Catalogue of Life. Wikidata adds conservation status, breeds and photos. Wikipedia adds descriptions.

**Why.** Specialists maintain it, it is current, and its licence (CC BY 4.0) allows reuse. Counting species in Wikidata gave 16,667 ants, partly because older names and fossils are mixed in.

**Cost.** Three sources must be joined, and they disagree. See the next record.

**Not used.** The IUCN Red List forbids republishing its data without permission. Animal Diversity Web appears to allow non-commercial use only.

## 3. A name is not enough to join two sources

**Choice.** Animals are joined by the ID that Wikidata records, then by name. A match by name must also be in the right order or class.

**Why.** The first version trusted names and got animals wrong:

- *Anthophila* is the scientific name of the bees, and also of a genus of moths.
- The ID `Q726` is the horse in Wikidata and a sea creature in the Catalogue of Life.
- *Mus musculus* is written *Mus (Mus) musculus* in one of them.
- Someone had named the silkworm "Don Hugo", so a common name must now appear in the animal's own article.

Each of these has a test.

**Cost.** Some animals stay unjoined. They can still be found, but they are not counted in the totals.

## 4. A group is a range of numbers

**Choice.** The tree is numbered so that everything inside a group lies between two numbers.

**Why.** "All insects" becomes one indexed lookup over a million species instead of a walk through the tree. The same numbers are stored with every passage, so text search can stay inside a group too.

**Cost.** A new build changes the numbers, and stored passages must be updated.

## 5. Everyday words get their own groups

**Choice.** Fish, bees, lizards, monkeys and a few others are made by joining several scientific groups.

**Why.** Science has no single group for them. Without this, "types of fish" would find nothing or include birds.

**Cost.** The list is written by hand, in [names.py](../src/faunagraph/ingest/names.py).

## 6. The proof can be tested, not only read

**Choice.** Every answer shows its records. The reader can hide those records and ask again, or add an animal they invented.

**Why.** A citation can be decoration. If hiding the records makes the app unable to answer, the answer came from them. An invented animal cannot be known from anywhere else.

**Cost.** Every search must respect hidden records, in both databases.

## 7. The model never writes a database query

**Choice.** The planner picks one of four tools and fills in typed values. Every Cypher query is written by hand and runs in read-only mode with a time limit.

**Why.** Generated queries can be wrong without looking wrong, and they let a user's text reach the database as code.

**Cost.** A new kind of question can need a new tool.

## 8. At most three model calls per question

**Choice.** One call plans, one writes, and one may rewrite if a citation check fails. Checking is ordinary code. The highest possible cost is reserved before each call.

**Why.** An open-ended agent loop has no upper limit on cost or time. Here both are known in advance.

**Cost.** Questions that need a long chain of lookups are out of reach.

## 9. Embeddings and reranking run locally

**Choice.** `bge-small-en-v1.5` and `ms-marco-MiniLM-L-6-v2`, both on the CPU.

**Why.** They are free, and no text leaves the computer to be indexed.

**Cost.** Indexing takes hours on a laptop, so the best-known animals go first and the job can be stopped at any time.
