from unittest.mock import MagicMock

import psycopg
import pytest
from opensearchpy import OpenSearch

from config import config
from indexer import opensearch

from .factories import create_group_extra, create_organisation, create_package, create_package_extra, create_resource


@pytest.fixture
def opensearch_url():
    return config.OPENSEARCH_URL


@pytest.fixture
def opensearch_datasets_name():
    return "datasets-test"


@pytest.fixture
def opensearch_datasets_prefix(opensearch_datasets_name):
    return f"{opensearch_datasets_name}-"


@pytest.fixture
def opensearch_datasets_template_name(opensearch_datasets_prefix):
    return f"{opensearch_datasets_prefix}template"


@pytest.fixture
def opensearch_collections_name():
    return "collections-test"


@pytest.fixture
def opensearch_collections_prefix(opensearch_collections_name):
    return f"{opensearch_collections_name}-"


@pytest.fixture
def opensearch_collections_template_name(opensearch_collections_prefix):
    return f"{opensearch_collections_prefix}template"


@pytest.fixture(autouse=True)
def override_opensearch_settings(opensearch_datasets_name, opensearch_collections_name):
    # Ensure that our tests all operate on a different opensearch prefix
    config.DATASETS_INDEX["name"] = opensearch_datasets_name
    config.DATASETS_INDEX["priority"] = 101
    config.COLLECTIONS_INDEX["name"] = opensearch_collections_name
    config.COLLECTIONS_INDEX["priority"] = 101


@pytest.fixture
def clear_opensearch(
    opensearch_datasets_prefix,
    opensearch_datasets_template_name,
    opensearch_collections_prefix,
    opensearch_collections_template_name,
):
    def _clear(client):
        client.indices.delete(index=f"{opensearch_datasets_prefix}*", ignore=[404])
        client.indices.delete_index_template(name=opensearch_datasets_template_name, ignore=[404])
        client.indices.delete(index=f"{opensearch_collections_prefix}*", ignore=[404])
        client.indices.delete_index_template(name=opensearch_collections_template_name, ignore=[404])
        client.indices.delete(index="other-test", ignore=[404])

    return _clear


@pytest.fixture
def opensearch_client(opensearch_url, clear_opensearch):
    client = OpenSearch(hosts=[config.OPENSEARCH_URL])

    clear_opensearch(client)
    yield client
    clear_opensearch(client)


@pytest.fixture
def configured_opensearch_client(opensearch_client):
    opensearch.setup_indices()
    return opensearch_client


@pytest.fixture
def postgres_dsn():
    base = config.POSTGRES_DSN or "postgresql://localhost/postgres"
    return base + "-test"


@pytest.fixture(autouse=True)
def override_postgres_settings(postgres_dsn, ckan_connection, monkeypatch):
    # Ensure that our tests all operate on a test postgres DB
    monkeypatch.setattr(config, "POSTGRES_DSN", postgres_dsn)
    yield
    cursor = ckan_connection.cursor()
    cursor.execute('TRUNCATE TABLE "resource", "package", "group", "group_extra";')


@pytest.fixture
def ckan_connection(postgres_dsn):
    connection = psycopg.connect(postgres_dsn, autocommit=True)
    yield connection
    connection.close()


@pytest.fixture
def organisation_factory(ckan_connection):
    def _create(**kwargs):
        return create_organisation(ckan_connection, **kwargs)

    return _create


@pytest.fixture
def package_factory(ckan_connection):
    def _create(**kwargs):
        return create_package(ckan_connection, **kwargs)

    return _create


@pytest.fixture
def package_extra_factory(ckan_connection):
    def _create(package_id, key, value):
        return create_package_extra(ckan_connection, package_id=package_id, key=key, value=value)

    return _create


@pytest.fixture
def group_extra_factory(ckan_connection):
    def _create(group_id, key, value):
        return create_group_extra(ckan_connection, group_id=group_id, key=key, value=value)

    return _create


@pytest.fixture
def resource_factory(ckan_connection):
    def _create(package_id, **kwargs):
        return create_resource(ckan_connection, package_id=package_id, **kwargs)

    return _create


@pytest.fixture
def collections_with_topics():
    return [
        {
            "name": "collection-name",
            "topics": [
                {
                    "slug": "test-topic",
                    "title": "test topic",
                    "description": "Test <p>description</p>",
                    "page-last-reviewed": "2026-08-28T00:00:00Z",
                    "topic": "business-and-economy",
                    "formats": ["CSV", "PDF"],
                    "keywords": ["economy", "trade"],
                    "organisations": [],
                },
            ],
        },
    ]


@pytest.fixture
def collection_factory(collections_with_topics, monkeypatch):
    monkeypatch.setattr("indexer.opensearch.get_datagovuk_collections", lambda: collections_with_topics)


@pytest.fixture
def no_collections(monkeypatch):
    monkeypatch.setattr("indexer.opensearch.get_datagovuk_collections", list)


@pytest.fixture
def failing_bulk_index(monkeypatch):
    async def _failing_bulk_index(*args, **kwargs):
        yield False, {"error": "something went wrong"}

    monkeypatch.setattr(opensearch.helpers, "async_streaming_bulk", _failing_bulk_index)


@pytest.fixture
def mock_bulk_with_error(monkeypatch):
    mock = MagicMock(return_value=(0, ["some error"]))
    monkeypatch.setattr(opensearch.helpers, "bulk", mock)
    return mock
