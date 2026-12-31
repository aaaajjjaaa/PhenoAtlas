"""Transactional persistence for the per-document linked reader."""

from dataclasses import dataclass, field
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
from uuid import UUID

from neo4j import GraphDatabase
from neo4j.exceptions import DriverError, Neo4jError

from graph_model import build_sample_graph


LOGGER = logging.getLogger(__name__)
PROJECT = Path(__file__).resolve().parent
RUNTIME = PROJECT
_CONNECTION_ERRORS = (Neo4jError, DriverError, OSError, ValueError)


@dataclass(frozen=True)
class GraphConnection:
    uri: str
    user: str
    password: str = field(repr=False)
    database: str = 'neo4j'


def load_connection():
    filename = Path(os.environ.get('PHENOTYPE_GRAPH_CONFIG') or (RUNTIME / 'graph-connection.json'))
    try:
        with filename.open(encoding='utf-8-sig') as handle:
            values = json.load(handle)
        return GraphConnection(values['uri'], values['user'], values['password'], values.get('database', 'neo4j'))
    except FileNotFoundError:
        return None
    except (KeyError, TypeError, ValueError, OSError):
        LOGGER.warning('Invalid linked graph connection configuration')
        return None


def _document_fields(record):
    return {key: record[key] for key in ('id', 'scope', 'source_id', 'title', 'text', 'diagnostics')}


def _delete_children(tx, document_id, scope):
    tx.run('''MATCH (d:Document {id: $id, scope: $scope})-[:HAS_MENTION|HAS_ENTITY]->(item)
              DETACH DELETE item''', id=document_id, scope=scope).consume()


class GraphStore:
    def __init__(self, connection):
        self.database = connection.database
        self.driver = GraphDatabase.driver(connection.uri, auth=(connection.user, connection.password),
                                           connection_timeout=2, connection_acquisition_timeout=3,
                                           max_transaction_retry_time=2)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.driver.close()

    def initialize(self):
        with self.driver.session(database=self.database) as session:
            session.run('CREATE CONSTRAINT linked_document_id IF NOT EXISTS '
                        'FOR (d:Document) REQUIRE d.id IS UNIQUE').consume()

    def verify(self):
        with self.driver.session(database=self.database) as session:
            return session.run('RETURN 1 AS connected').single(strict=True)['connected'] == 1

    @staticmethod
    def _save(tx, graph):
        document = graph['document']
        key = {'id': document['id'], 'scope': document['scope']}
        digest = sha256(json.dumps(graph, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()
        # The dependent property update takes the document write lock before the snapshot is read.
        saved = tx.run('''MERGE (d:Document {id: $id})
                          ON CREATE SET d.scope = $scope
                          WITH d WHERE d.scope = $scope
                          SET d.revision = coalesce(d.revision, 0) + 1
                          RETURN d.digest AS digest''', **key).single()
        if saved is None:
            raise ValueError('Document scope does not match')
        if saved['digest'] == digest:
            return
        _delete_children(tx, key['id'], key['scope'])
        tx.run('''MATCH (d:Document {id: $id, scope: $scope})
                  SET d += $document, d.digest = $digest''', **key, document=document, digest=digest).consume()
        tx.run('''MATCH (d:Document {id: $id, scope: $scope})
                  UNWIND $nodes AS entry
                  CREATE (d)-[:HAS_ENTITY]->(e:Entity)
                  SET e = entry.value, e.position = entry.position''', **key,
               nodes=[{'value': node, 'position': pos} for pos, node in enumerate(graph['nodes'])]).consume()
        tx.run('''MATCH (d:Document {id: $id, scope: $scope})
                  UNWIND $mentions AS entry
                  MATCH (d)-[:HAS_ENTITY]->(e:Entity {id: entry.value.node_id})
                  CREATE (d)-[:HAS_MENTION]->(m:Mention)-[:REFERS_TO]->(e)
                  SET m = entry.value, m.position = entry.position''', **key,
               mentions=[{'value': mention, 'position': pos} for pos, mention in enumerate(graph['mentions'])]).consume()
        tx.run('''MATCH (d:Document {id: $id, scope: $scope})
                  UNWIND $edges AS entry
                  MATCH (d)-[:HAS_ENTITY]->(a:Entity {id: entry.value.from}),
                        (d)-[:HAS_ENTITY]->(b:Entity {id: entry.value.to})
                  CREATE (a)-[r:RELATED]->(b)
                  SET r = entry.value, r.position = entry.position''', **key,
               edges=[{'value': edge, 'position': pos} for pos, edge in enumerate(graph['edges'])]).consume()

    def save(self, graph):
        with self.driver.session(database=self.database) as session:
            session.execute_write(self._save, graph)

    @staticmethod
    def _load(tx, document_id, scope):
        # One statement returns a consistent document snapshot. Each subquery aggregates independently.
        record = tx.run('''MATCH (d:Document {id: $id, scope: $scope})
             CALL (d) {
               MATCH (d)-[:HAS_ENTITY]->(e:Entity)
               WITH e ORDER BY e.position
               RETURN collect(e{.id, .type, .label, .identifier, .aliases}) AS nodes
             }
             CALL (d) {
               MATCH (d)-[:HAS_MENTION]->(m:Mention)
               WITH m ORDER BY m.position
               RETURN collect(m{.id, .node_id, .start, .end}) AS mentions
             }
             CALL (d) {
               MATCH (d)-[:HAS_ENTITY]->(a:Entity)-[r:RELATED]->(b:Entity)<-[:HAS_ENTITY]-(d)
               WITH r ORDER BY r.position
               RETURN collect(r{.id, .from, .to, .type}) AS edges
             }
             RETURN properties(d) AS document, nodes, mentions, edges''', id=document_id, scope=scope).single()
        if record is None:
            return None
        graph = dict(record)
        graph['document'] = _document_fields(graph['document'])
        return graph

    def load(self, document_id, scope):
        with self.driver.session(database=self.database) as session:
            return session.execute_read(self._load, document_id, scope)

    def sync(self, graph):
        def save_and_read(tx):
            self._save(tx, graph)
            return self._load(tx, graph['document']['id'], graph['document']['scope'])

        with self.driver.session(database=self.database) as session:
            return session.execute_write(save_and_read)

    def delete_test_scope(self, scope):
        if not scope.startswith('test:'):
            raise ValueError('Only test scopes may be deleted')
        UUID(scope.removeprefix('test:'))

        def remove(tx):
            documents = list(tx.run('MATCH (d:Document {scope: $scope}) RETURN d.id AS id', scope=scope))
            for item in documents:
                _delete_children(tx, item['id'], scope)
            tx.run('MATCH (d:Document {scope: $scope}) DELETE d', scope=scope).consume()

        with self.driver.session(database=self.database) as session:
            session.execute_write(remove)


def resolve_graph(graph, store=None):
    """Return the Neo4j snapshot when synchronized, otherwise the article's local result."""
    try:
        if store is not None:
            synced = store.sync(graph)
        elif (config := load_connection()) is not None:
            with GraphStore(config) as local_store:
                synced = local_store.sync(graph)
        else:
            synced = None
        return (synced, True) if synced is not None else (graph, False)
    except _CONNECTION_ERRORS as error:
        LOGGER.warning('Linked graph did not synchronize (%s)', type(error).__name__)
        return graph, False


def main():
    import argparse

    parser = argparse.ArgumentParser(description='Check the dedicated Neo4j instance or import public samples')
    parser.add_argument('command', choices=['check', 'import-samples'])
    command = parser.parse_args().command
    config = load_connection()
    if config is None:
        parser.exit(1, 'Dedicated Neo4j configuration is unavailable.\n')
    try:
        with GraphStore(config) as store:
            if command == 'check':
                if not store.verify():
                    parser.exit(1, 'Dedicated Neo4j did not respond.\n')
                print('Authenticated Bolt connection verified.')
                return
            store.initialize()
            for path in sorted((PROJECT / 'test_data').glob('*.json')):
                graph = build_sample_graph(json.loads(path.read_text(encoding='utf-8')), source_id=path.stem)
                restored = store.sync(graph)
                if restored != graph:
                    parser.exit(1, f'Public sample {path.stem} failed round-trip validation.\n')
                print(f'{path.stem}: {len(restored["nodes"])} entities, {len(restored["mentions"])} mentions, '
                      f'{len(restored["edges"])} relationships')
    except _CONNECTION_ERRORS as error:
        parser.exit(1, f'Dedicated Neo4j operation failed ({type(error).__name__}).\n')


if __name__ == '__main__':
    main()
