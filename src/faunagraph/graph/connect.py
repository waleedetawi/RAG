"""One place that opens the connection to Neo4j."""

from neo4j import Driver, GraphDatabase

from faunagraph.config import Settings


def connect(settings: Settings) -> Driver:
    return GraphDatabase.driver(
        settings.neo4j_uri,
        auth=("neo4j", settings.neo4j_password.get_secret_value()),
        connection_timeout=5,
        # An empty database makes Neo4j print long notes about names it has not seen yet.
        notifications_min_severity="OFF",
    )
