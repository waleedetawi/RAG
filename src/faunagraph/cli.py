"""Command line entry point: `uv run faunagraph --help`."""

import json
import time
from pathlib import Path
from typing import Annotated

import typer

from faunagraph.config import Settings
from faunagraph.ingest.files import write_json

app = typer.Typer(no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False)


@app.command()
def doctor() -> None:
    """Check that both databases answer and that a key is set. Costs nothing."""
    from qdrant_client import QdrantClient

    from faunagraph.graph.connect import connect

    settings = Settings()
    healthy = True
    try:
        QdrantClient(url=settings.qdrant_url, timeout=5).get_collections()
        typer.echo("Qdrant:     ok")
    except Exception as error:
        healthy = False
        typer.echo(f"Qdrant:     not reachable ({type(error).__name__})")
    try:
        with connect(settings) as driver:
            driver.verify_connectivity()
        typer.echo("Neo4j:      ok")
    except Exception as error:
        healthy = False
        typer.echo(f"Neo4j:      not reachable ({type(error).__name__})")
    has_key = bool(settings.openai_api_key.get_secret_value().strip())
    typer.echo(f"OpenAI key: {'set' if has_key else 'missing, add it to .env'}")
    if not healthy:
        raise typer.Exit(1)


@app.command()
def ping_llm() -> None:
    """Make one tiny paid call and show what it cost."""
    from langchain_core.messages import HumanMessage

    from faunagraph.llm.client import build_chat
    from faunagraph.llm.ledger import BudgetExceededError

    try:
        chat = build_chat(Settings(), max_output=50)
        reply = chat.invoke([HumanMessage("Reply with one short animal fact.")], "ping")
    except (ValueError, BudgetExceededError) as error:
        typer.echo(str(error))
        raise typer.Exit(1) from error
    typer.echo(reply.text)
    spend()


@app.command()
def spend() -> None:
    """Show how much has been spent."""
    from faunagraph.llm.ledger import Ledger

    settings = Settings()
    ledger = Ledger(settings.ledger_path, settings.daily_limit_usd, settings.total_limit_usd)
    used = ledger.spend()
    typer.echo(f"Today: ${used.today_usd:.6f} of ${settings.daily_limit_usd}")
    typer.echo(f"Total: ${used.total_usd:.6f} of ${settings.total_limit_usd} ({used.calls} calls)")


@app.command()
def ingest(
    parts: Annotated[
        int | None, typer.Option(min=1, help="Stop after this many parts of Wikipedia.")
    ] = None,
) -> None:
    """Download, clean and join the animal data. Safe to stop and run again."""
    from faunagraph.ingest.build import build, load_wanted
    from faunagraph.ingest.col import convert, download
    from faunagraph.ingest.names import MAIN_ARTICLES, MORE_ARTICLES
    from faunagraph.ingest.wikidata import download_facts
    from faunagraph.ingest.wikipedia import download_articles, download_everyday

    data = Settings().data_dir
    col, facts, wiki = (data / "raw" / name for name in ("col", "wikidata", "wikipedia"))
    convert(download(col, log=typer.echo), col, log=typer.echo)
    download_facts(facts, log=typer.echo)
    used = download_articles(wiki, load_wanted(facts), parts, log=typer.echo)
    used.append(download_everyday(wiki, [*MAIN_ARTICLES, *MORE_ARTICLES], log=typer.echo))
    out = data / "build" / (f"parts-{parts}" if parts else "full")
    report = build(col, facts, wiki, used, out)
    for key in ("nodes", "edges", "articles", "passages"):
        typer.echo(f"{key:9} {report[key]:>10,}")
    typer.echo(f"Saved in {out}. Details are in report.json.")


@app.command()
def graph(
    build: Annotated[str, typer.Argument(help="Folder name in data/build.")] = "full",
) -> None:
    """Load the family tree into Neo4j, replacing the current graph."""
    from faunagraph.graph.connect import connect
    from faunagraph.graph.load import load_graph

    settings = Settings()
    with connect(settings) as driver:
        load_graph(driver, settings.data_dir / "build" / build, log=typer.echo)


@app.command()
def index(
    build: Annotated[str, typer.Argument(help="Folder name in data/build.")] = "full",
    limit: Annotated[
        int | None, typer.Option(min=1, help="Stop at this many passages. Default: all.")
    ] = None,
    threads: Annotated[int | None, typer.Option(min=1, help="CPU threads to use.")] = None,
) -> None:
    """Embed passages, best-known animals first. Safe to stop and run again."""
    from qdrant_client import QdrantClient

    from faunagraph.vectors.embedder import Embedder
    from faunagraph.vectors.index import index_passages
    from faunagraph.vectors.store import PassageStore, create_collection

    settings = Settings()
    client = QdrantClient(url=settings.qdrant_url, timeout=120)
    embedder = Embedder(settings.embedding_model, threads)
    store = PassageStore(client, embedder)
    create_collection(client, store.name)
    folder = settings.data_dir / "vectors"
    index_passages(
        settings.data_dir / "build" / build, folder, store, embedder, limit, log=typer.echo
    )
    typer.echo(f"{store.count():,} passages can be searched")


@app.command()
def make_sample(
    build: Annotated[str, typer.Argument(help="Folder name in data/build.")] = "full",
    known: Annotated[int, typer.Option(min=1, help="Best-known animals to add.")] = 3000,
    articles: Annotated[int, typer.Option(min=1)] = 700,
) -> None:
    """Write the small dataset that ships with the repository."""
    from faunagraph.starter import FOLDER, make_starter

    data = Settings().data_dir
    counts = make_starter(data / "build" / build, FOLDER, known, articles)
    typer.echo(json.dumps(counts, indent=1))


@app.command()
def load_sample(
    replace: Annotated[bool, typer.Option(help="Replace a graph that is already loaded.")] = False,
) -> None:
    """Set up the small dataset that ships with the repository. Free, takes a few minutes."""
    from qdrant_client import QdrantClient

    from faunagraph.graph.connect import connect
    from faunagraph.graph.load import load_graph, loaded_build
    from faunagraph.starter import FOLDER
    from faunagraph.vectors.embedder import Embedder
    from faunagraph.vectors.index import index_passages
    from faunagraph.vectors.store import PassageStore, create_collection

    settings = Settings()
    with connect(settings) as driver:
        current = loaded_build(driver)
        if current not in (None, FOLDER.name) and not replace:
            typer.echo(f"The graph '{current}' is loaded. Use --replace to replace it.")
            raise typer.Exit(1)
        if current == FOLDER.name:
            typer.echo("The sample graph is already loaded")
        else:
            load_graph(driver, FOLDER, log=typer.echo)
    client = QdrantClient(url=settings.qdrant_url, timeout=120)
    embedder = Embedder(settings.embedding_model)
    store = PassageStore(client, embedder)
    create_collection(client, store.name)
    index_passages(FOLDER, settings.data_dir / "vectors", store, embedder, log=typer.echo)
    typer.echo("Ready. Start the app with: uv run faunagraph serve")


@app.command()
def record(
    out: Annotated[Path, typer.Option()] = Path("web/public/recordings.json"),
    questions: Annotated[Path, typer.Option()] = Path("web/demo-questions.json"),
) -> None:
    """Save real answers for the free public demo. Paid: about $0.003."""
    from faunagraph.demo import record as record_demo
    from faunagraph.service import Service

    settings = Settings()
    service = Service(settings)
    service.warm_up()
    try:
        asked = json.loads(questions.read_text(encoding="utf-8"))
        write_json(out, record_demo(asked, service, settings, log=typer.echo))
    finally:
        service.close()


@app.command()
def ask(question: str) -> None:
    """Ask one question in the terminal. Paid: about $0.001."""
    from faunagraph.service import Service

    service = Service(Settings())
    try:
        events = service.ask(question, [])
        while events:
            following = None
            for event in events:
                if event["type"] == "step":
                    typer.echo(f"  {event['node']}: {event['detail']} ({event['ms']} ms)")
                elif event["type"] == "choice":
                    typer.echo(event["question"])
                    for number, option in enumerate(event["options"], 1):
                        typer.echo(f"  {number}. {option['label']}")
                    number = typer.prompt("Number", type=int, default=1)
                    chosen = event["options"][min(max(number, 1), len(event["options"])) - 1]
                    following = service.choose(event["run_id"], chosen["qid"])
                else:
                    typer.echo(f"\n[{event['status']}] {event['answer']}\n")
                    for n, item in enumerate(event["evidence"], 1):
                        typer.echo(f"  [E{n}] {item['title']}: {item['text'][:110]}")
                    typer.echo(f"\n{event['llm_calls']} model calls, ${event['cost_usd']:.6f}")
            events = following  # type: ignore[assignment]
    finally:
        service.close()


@app.command()
def evaluate(
    build: Annotated[str, typer.Argument(help="Folder name in data/build.")] = "full",
    folder: Annotated[Path, typer.Option(help="Where questions and results are kept.")] = Path(
        "eval"
    ),
) -> None:
    """Compare four setups on questions with known answers. Paid: about $0.20 the first time."""
    from faunagraph.evaluate import run as evaluation
    from faunagraph.evaluate.questions import build_questions, lesser_known, save
    from faunagraph.llm.client import build_chat
    from faunagraph.service import Service
    from faunagraph.vectors.embedder import Embedder
    from faunagraph.vectors.index import index_passages

    settings = Settings()
    service = Service(settings)
    chat = build_chat(settings, max_output=700)
    try:
        path = folder / "questions.json"
        if not path.exists():
            source = settings.data_dir / "build" / build
            lesser = lesser_known(source)
            index_passages(
                source,
                settings.data_dir / "vectors",
                service.passages,
                Embedder(settings.embedding_model),
                only=lesser,
                log=typer.echo,
            )
            made = build_questions(
                source,
                service.passages.which_exist,
                lesser,
                chat,
                folder / "handwritten.json",
            )
            save(made, path)
        questions = json.loads(path.read_text(encoding="utf-8"))
        typer.echo(f"{len(questions)} questions")
        found = evaluation.retrieval(questions, service)
        write_json(folder / "retrieval.json", found)
        typer.echo(json.dumps(found, indent=1))
        rows = evaluation.run(questions, service, chat, folder / "answers.json", log=typer.echo)
        table = evaluation.table(questions, rows)
        (folder / "results.md").write_text(table + "\n", encoding="utf-8")
        typer.echo(table)
    finally:
        service.close()


@app.command()
def bench_search(
    folder: Annotated[Path, typer.Option(help="Where results are kept.")] = Path("eval"),
) -> None:
    """Compare the vector graph with a full scan at the current size. Free."""
    from qdrant_client import QdrantClient

    from faunagraph.evaluate.run import index_quality
    from faunagraph.vectors.embedder import Embedder
    from faunagraph.vectors.store import PassageStore

    settings = Settings()
    embedder = Embedder(settings.embedding_model)
    store = PassageStore(QdrantClient(url=settings.qdrant_url, timeout=60), embedder)
    questions = json.loads((folder / "questions.json").read_text(encoding="utf-8"))
    result = index_quality(store, embedder, [item["question"] for item in questions])
    path = folder / "search.json"
    results = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    results = [old for old in results if old["passages"] != result["passages"]]
    write_json(path, sorted([*results, result], key=lambda item: item["passages"]))
    typer.echo(json.dumps(result, indent=1))


@app.command()
def serve(port: Annotated[int, typer.Option(min=1, max=65535)] = 8000) -> None:
    """Start the web app on this computer only."""
    import uvicorn

    uvicorn.run("faunagraph.api.app:create_app", factory=True, host="127.0.0.1", port=port)


@app.command()
def bench_embed(
    count: Annotated[int, typer.Option(min=1)] = 5000,
    batch_size: Annotated[int, typer.Option(min=1)] = 32,
    threads: Annotated[int | None, typer.Option(min=1)] = None,
) -> None:
    """Time the embedder on real passages."""
    from faunagraph.ingest.chunk import Passage
    from faunagraph.vectors.embedder import Embedder

    settings = Settings()
    path = settings.data_dir / "sample.jsonl"
    if not path.exists():
        typer.echo("No sample found. Run `faunagraph sample` first.")
        raise typer.Exit(1)
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    step = max(1, len(rows) // count)
    texts = [
        Passage(row["qid"], row["title"], row["section"], row["text"]).embedding_text
        for row in rows[::step][:count]
    ]
    embedder = Embedder(settings.embedding_model, threads)
    embedder.embed(texts[:64], batch_size)  # Warm up, so model loading is not timed.
    start = time.perf_counter()
    embedder.embed(texts, batch_size)
    seconds = time.perf_counter() - start
    rate = len(texts) / seconds
    hours = 1e6 / rate / 3600
    typer.echo(f"{len(texts)} passages in {seconds:.1f}s: {rate:.1f}/s, {hours:.1f}h per million")


if __name__ == "__main__":
    app()
