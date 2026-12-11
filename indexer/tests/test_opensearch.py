from datetime import UTC, date, datetime
from unittest.mock import call, patch
from uuid import uuid5

import opensearchpy
import pytest
from freezegun import freeze_time
from opensearchpy import AsyncHttpConnection, RequestsHttpConnection

from config import config
from indexer import opensearch


def test_get_client_no_opensearch_url_raises_exception():
    old_opensearch_url = config.OPENSEARCH_URL
    config.OPENSEARCH_URL = None
    with pytest.raises(opensearch.BadlyConfiguredError):
        opensearch.get_client()
    config.OPENSEARCH_URL = old_opensearch_url


def test_get_client_success():
    client = opensearch.get_client()
    assert client.ping() is True


def _get_template_properties(client, template_name):
    templates = client.indices.get_index_template(name=template_name)
    assert templates["index_templates"][0]["name"] == template_name
    return templates["index_templates"][0]["index_template"]["template"]["mappings"]["properties"]


def test_setup_indices_adds_index_templates_successfully(
    opensearch_datasets_template_name,
    opensearch_collections_template_name,
    opensearch_client,
):
    opensearch.setup_indices()

    datasets_properties = _get_template_properties(opensearch_client, opensearch_datasets_template_name)
    assert datasets_properties["uuid"]["type"] == "keyword"
    assert "collection" not in datasets_properties
    assert datasets_properties["resources"]["type"] == "object"
    assert datasets_properties["resources"]["dynamic"] in {False, "false"}
    assert datasets_properties["resources"]["properties"] == {
        "format": {"type": "keyword", "normalizer": "lowercase_normalizer"},
    }
    assert datasets_properties["resources_formats"] == {"type": "keyword", "normalizer": "lowercase_normalizer"}
    assert datasets_properties["additional_information"] == {"type": "object", "enabled": False}
    licence_properties = datasets_properties["licence"]["properties"]
    assert licence_properties["slug"]["type"] == "keyword"
    assert licence_properties["title"]["type"] == "keyword"
    assert licence_properties["url"] == {
        "type": "keyword",
        "index": False,
        "doc_values": False,
    }
    assert datasets_properties["licence_custom"]["type"] == "keyword"
    assert datasets_properties["contact_email"]["type"] == "keyword"
    assert datasets_properties["foi_email"]["type"] == "keyword"
    assert datasets_properties["foi_web"]["type"] == "keyword"
    collections_properties = _get_template_properties(opensearch_client, opensearch_collections_template_name)
    assert collections_properties["uuid"]["type"] == "keyword"
    assert collections_properties["collection"]["type"] == "keyword"
    assert collections_properties["topic_slug"] == {"type": "keyword"}
    assert collections_properties["keywords"] == {"type": "keyword"}
    assert collections_properties["formats"] == {"type": "keyword", "normalizer": "lowercase_normalizer"}


def _get_utc(dt):
    return dt.replace(tzinfo=None)


def test_index_opensearch_correctly(
    collection_factory,
    collections_with_topics,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
    opensearch_collections_name,
):
    collection = collections_with_topics[0]
    topic = collection["topics"][0]
    topic_uuid = uuid5(config.NAMESPACE_UUID, collection["name"] + topic["slug"])

    package_1, org_1 = package_factory()
    package_2, org_2 = package_factory()

    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed_package_1 = opensearch_client.get(
        index=f"{opensearch_datasets_name}",
        id=str(package_1["id"]),
    )["_source"]
    assert indexed_package_1["title"] == package_1["title"]
    assert indexed_package_1["slug"] == package_1["name"]
    assert indexed_package_1["description_raw"] == package_1["notes"]
    assert indexed_package_1["created_at"] == _get_utc(package_1["metadata_created"]).isoformat()
    assert indexed_package_1["updated_at"] == _get_utc(package_1["metadata_modified"]).isoformat()
    assert indexed_package_1["organisations"][0]["uuid"] == package_1["owner_org"]
    assert indexed_package_1["organisations"][0]["slug"] == org_1["name"]
    assert indexed_package_1["organisations"][0]["name"] == org_1["title"]

    indexed_package_2 = opensearch_client.get(
        index=f"{opensearch_datasets_name}",
        id=str(package_2["id"]),
    )["_source"]
    assert indexed_package_2["title"] == package_2["title"]
    assert indexed_package_2["slug"] == package_2["name"]
    assert indexed_package_2["description_raw"] == package_2["notes"]
    assert indexed_package_2["created_at"] == _get_utc(package_2["metadata_created"]).isoformat()
    assert indexed_package_2["updated_at"] == _get_utc(package_2["metadata_modified"]).isoformat()
    assert indexed_package_2["organisations"][0]["uuid"] == package_2["owner_org"]
    assert indexed_package_2["organisations"][0]["slug"] == org_2["name"]
    assert indexed_package_2["organisations"][0]["name"] == org_2["title"]

    indexed_collection = opensearch_client.get(
        index=f"{opensearch_collections_name}",
        id=str(topic_uuid),
    )["_source"]
    assert indexed_collection["title"] == topic["title"]
    assert indexed_collection["slug"] == "test-topic"
    assert indexed_collection["collection"] == "collection-name"
    assert indexed_collection["description"] == "Test description"
    assert indexed_collection["description_raw"] == topic["description"]
    assert indexed_collection["organisations"] == []
    assert indexed_collection["updated_at"] == topic["page-last-reviewed"]
    assert indexed_collection["topic_slug"] == topic["topic"]
    assert indexed_collection["keywords"] == topic["keywords"]
    assert indexed_collection["formats"] == topic["formats"]

    with pytest.raises(opensearchpy.exceptions.NotFoundError):
        opensearch_client.get(index=opensearch_datasets_name, id=str(topic_uuid))
    with pytest.raises(opensearchpy.exceptions.NotFoundError):
        opensearch_client.get(index=opensearch_collections_name, id=str(package_1["id"]))


def test_index_opensearch_indexes_additional_information(
    collection_factory,
    package_factory,
    package_extra_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    package_extra_factory(package["id"], key="guid", value="abc-123")
    package_extra_factory(package["id"], key="metadata-date", value="2026-01-01T00:00:00")
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert {"key": "guid", "value": "abc-123", "type": "string"} in indexed["additional_information"]
    assert {"key": "metadata-date", "value": "2026-01-01T00:00:00", "type": "string"} in indexed[
        "additional_information"
    ]


def test_index_opensearch_additional_information_empty_when_no_extras(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed["additional_information"] == []


def test_index_opensearch_is_harvested_true_when_additional_information_present(
    collection_factory,
    package_factory,
    package_extra_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    package_extra_factory(package["id"], key="guid", value="test")
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed["is_harvested"] is True


def test_index_opensearch_is_harvested_false_when_no_additional_information(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed["is_harvested"] is False


def test_index_opensearch_indexes_topic(
    collection_factory,
    package_factory,
    package_extra_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    package_extra_factory(package["id"], key="theme-primary", value="business-and-economy")
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed["topic_slug"] == "business-and-economy"
    assert indexed["topic"] == "Business and economy"


def test_index_opensearch_indexes_empty_topic(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed["topic_slug"] is None
    assert indexed["topic"] is None


def test_index_opensearch_ignores_unknown_topic(
    collection_factory,
    package_factory,
    package_extra_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    package_extra_factory(package["id"], key="theme-primary", value="not-a-real-topic")
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed["topic_slug"] is None
    assert indexed["topic"] is None


def test_index_opensearch_indexes_licence(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory(license_id="uk-ogl")
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed["licence"] == {
        "slug": "uk-ogl",
        "title": "UK Open Government Licence (OGL)",
        "url": "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/",
    }


def test_index_opensearch_indexes_licence_without_url(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory(license_id="other-open")
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed["licence"] == {"slug": "other-open", "title": "Other (Open)", "url": None}


@pytest.mark.parametrize("license_id", ["not-a-real-licence", None])
def test_index_opensearch_licence_empty_when_unknown_or_missing(
    license_id,
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory(license_id=license_id)
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed["licence"] is None


def test_index_opensearch_indexes_licence_custom_stripping_json_characters(
    collection_factory,
    package_factory,
    package_extra_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    package_extra_factory(package["id"], key="licence", value='["Custom licence terms"]')
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed["licence_custom"] == "Custom licence terms"


def test_index_opensearch_indexes_licence_custom_plain_value(
    collection_factory,
    package_factory,
    package_extra_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    package_extra_factory(package["id"], key="licence", value="Custom licence terms")
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed["licence_custom"] == "Custom licence terms"


def test_index_opensearch_licence_custom_empty_when_no_extra(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed["licence_custom"] is None


CONTACT_FIELDS = [
    ("contact-email", "contact_email"),
    ("foi-email", "foi_email"),
    ("foi-web", "foi_web"),
]


@pytest.mark.parametrize(("extra_key", "indexed_field"), CONTACT_FIELDS)
def test_index_opensearch_indexes_contact_from_package_extras(
    extra_key,
    indexed_field,
    collection_factory,
    package_factory,
    package_extra_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    package_extra_factory(package["id"], key=extra_key, value="package-value")
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed[indexed_field] == "package-value"


@pytest.mark.parametrize(("extra_key", "indexed_field"), CONTACT_FIELDS)
def test_index_opensearch_falls_back_to_org_extras_for_contact(
    extra_key,
    indexed_field,
    collection_factory,
    package_factory,
    group_extra_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, organisation = package_factory()
    group_extra_factory(organisation["id"], key=extra_key, value="org-value")
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed[indexed_field] == "org-value"


@pytest.mark.parametrize(("extra_key", "indexed_field"), CONTACT_FIELDS)
def test_index_opensearch_prefers_package_extras_over_org_extras_for_contact(
    extra_key,
    indexed_field,
    collection_factory,
    package_factory,
    package_extra_factory,
    group_extra_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, organisation = package_factory()
    package_extra_factory(package["id"], key=extra_key, value="package-value")
    group_extra_factory(organisation["id"], key=extra_key, value="org-value")
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed[indexed_field] == "package-value"


def test_index_opensearch_contact_empty_when_no_extras(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed["contact_email"] is None
    assert indexed["foi_email"] is None
    assert indexed["foi_web"] is None


def test_index_opensearch_ignores_inactive_org_extras_for_contact(
    collection_factory,
    package_factory,
    group_extra_factory,
    ckan_connection,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, organisation = package_factory()
    group_extra = group_extra_factory(organisation["id"], key="contact-email", value="org-value")
    ckan_connection.execute("UPDATE group_extra SET state = 'deleted' WHERE id = %s", (group_extra["id"],))
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed["contact_email"] is None


def test_index_opensearch_org_extras_do_not_duplicate_additional_information(
    collection_factory,
    package_factory,
    package_extra_factory,
    group_extra_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, organisation = package_factory()
    package_extra_factory(package["id"], key="guid", value="abc-123")
    group_extra_factory(organisation["id"], key="contact-email", value="contact@example.com")
    group_extra_factory(organisation["id"], key="foi-email", value="foi@example.com")
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed = opensearch_client.get(index=opensearch_datasets_name, id=str(package["id"]))["_source"]
    assert indexed["additional_information"] == [{"key": "guid", "value": "abc-123", "type": "string"}]


def test_index_opensearch_with_deleted_package_not_indexed(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    active_package, active_org = package_factory()
    deleted_package, _ = package_factory(state="deleted")
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    indexed_active_package = opensearch_client.get(
        index=f"{opensearch_datasets_name}",
        id=str(active_package["id"]),
    )["_source"]
    assert indexed_active_package["title"] == active_package["title"]
    assert indexed_active_package["slug"] == active_package["name"]
    assert indexed_active_package["description_raw"] == active_package["notes"]
    assert indexed_active_package["created_at"] == _get_utc(active_package["metadata_created"]).isoformat()
    assert indexed_active_package["updated_at"] == _get_utc(active_package["metadata_modified"]).isoformat()
    assert indexed_active_package["organisations"][0]["uuid"] == active_package["owner_org"]
    assert indexed_active_package["organisations"][0]["slug"] == active_org["name"]
    assert indexed_active_package["organisations"][0]["name"] == active_org["title"]

    with pytest.raises(opensearchpy.exceptions.NotFoundError):
        opensearch_client.get(index=f"{opensearch_datasets_name}", id=str(deleted_package["id"]))


def test_index_opensearch_with_no_notes_not_indexed(
    package_factory,
    collection_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory(notes=None)
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    with pytest.raises(opensearchpy.exceptions.NotFoundError):
        opensearch_client.get(index=f"{opensearch_datasets_name}", id=str(package["id"]))


def test_index_opensearch_with_no_indexing(
    no_collections,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    opensearch_client = configured_opensearch_client
    result = opensearch.index_opensearch()

    assert result is False
    with pytest.raises(opensearchpy.exceptions.NotFoundError):
        opensearch_client.get(index=f"{opensearch_datasets_name}", id="nonexistent")


@patch("indexer.opensearch.get_datagovuk_collections")
def test_index_opensearch_fails_if_no_collections(
    no_collections,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_prefix,
    opensearch_collections_prefix,
):
    package_factory()
    result = opensearch.index_opensearch()
    assert result is False
    assert not configured_opensearch_client.indices.get(index=f"{opensearch_datasets_prefix}*", ignore=[404])
    assert not configured_opensearch_client.indices.get(index=f"{opensearch_collections_prefix}*", ignore=[404])


@freeze_time("2026-08-28")
def test_index_opensearch_fails_if_no_ckan(
    collection_factory,
    configured_opensearch_client,
    opensearch_datasets_prefix,
    opensearch_collections_name,
):
    result = opensearch.index_opensearch()
    assert result is False
    assert not configured_opensearch_client.indices.get(index=f"{opensearch_datasets_prefix}*", ignore=[404])
    # Collections are indexed and published before CKAN, so they remain available
    collections_aliases = configured_opensearch_client.indices.get_alias(name=opensearch_collections_name)
    assert list(collections_aliases.keys()) == [f"{opensearch_collections_name}-2026-08-28t00.00.00+00.00"]


def test_index_opensearch_alias_moves_on_reindex(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
    opensearch_collections_name,
):
    package_factory()
    opensearch_client = configured_opensearch_client

    with freeze_time("2026-08-28"):
        opensearch.index_opensearch()
    first_datasets_aliases = opensearch_client.indices.get_alias(name=opensearch_datasets_name)
    first_collections_aliases = opensearch_client.indices.get_alias(name=opensearch_collections_name)

    package_factory()
    with freeze_time("2026-08-29"):
        opensearch.index_opensearch()
    second_datasets_aliases = opensearch_client.indices.get_alias(name=opensearch_datasets_name)
    second_collections_aliases = opensearch_client.indices.get_alias(name=opensearch_collections_name)

    first_datasets_index = f"{opensearch_datasets_name}-2026-08-28t00.00.00+00.00"
    first_collections_index = f"{opensearch_collections_name}-2026-08-28t00.00.00+00.00"
    assert list(first_datasets_aliases.keys()) == [first_datasets_index]
    assert list(first_collections_aliases.keys()) == [first_collections_index]
    assert list(second_datasets_aliases.keys()) == [f"{opensearch_datasets_name}-2026-08-29t00.00.00+00.00"]
    assert list(second_collections_aliases.keys()) == [f"{opensearch_collections_name}-2026-08-29t00.00.00+00.00"]

    aliases = opensearch_client.indices.get_alias(index=first_datasets_index)
    assert opensearch_datasets_name not in aliases[first_datasets_index]["aliases"]
    aliases = opensearch_client.indices.get_alias(index=first_collections_index)
    assert opensearch_collections_name not in aliases[first_collections_index]["aliases"]


def test_publish_index_only_moves_given_alias(
    configured_opensearch_client,
    opensearch_datasets_name,
    opensearch_collections_name,
):
    opensearch_client = configured_opensearch_client
    datasets_index = f"{opensearch_datasets_name}-x"
    collections_index = f"{opensearch_collections_name}-x"
    opensearch_client.indices.create(index=datasets_index)
    opensearch_client.indices.create(index=collections_index)

    opensearch.publish_index(index_name=datasets_index, index_alias=opensearch_datasets_name, number_of_replicas=0)
    opensearch.publish_index(
        index_name=collections_index,
        index_alias=opensearch_collections_name,
        number_of_replicas=0,
    )

    datasets_aliases = opensearch_client.indices.get_alias(name=opensearch_datasets_name)
    collections_aliases = opensearch_client.indices.get_alias(name=opensearch_collections_name)
    assert list(datasets_aliases.keys()) == [datasets_index]
    assert list(collections_aliases.keys()) == [collections_index]


def _get_number_of_replicas(client, index_name):
    settings = client.indices.get_settings(index=index_name)
    return settings[index_name]["settings"]["index"]["number_of_replicas"]


def test_new_indices_are_created_without_replicas(
    configured_opensearch_client,
    opensearch_datasets_name,
    opensearch_collections_name,
):
    opensearch_client = configured_opensearch_client
    datasets_index = f"{opensearch_datasets_name}-x"
    collections_index = f"{opensearch_collections_name}-x"
    opensearch_client.indices.create(index=datasets_index)
    opensearch_client.indices.create(index=collections_index)

    assert _get_number_of_replicas(opensearch_client, datasets_index) == "0"
    assert _get_number_of_replicas(opensearch_client, collections_index) == "0"


def test_publish_index_sets_number_of_replicas(
    configured_opensearch_client,
    opensearch_datasets_name,
):
    opensearch_client = configured_opensearch_client
    datasets_index = f"{opensearch_datasets_name}-x"
    opensearch_client.indices.create(index=datasets_index)

    opensearch.publish_index(index_name=datasets_index, index_alias=opensearch_datasets_name, number_of_replicas=1)

    assert _get_number_of_replicas(opensearch_client, datasets_index) == "1"


def test_index_opensearch_publishes_with_configured_replicas(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
    opensearch_collections_name,
):
    package_factory()
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch()

    datasets_index = next(iter(opensearch_client.indices.get_alias(name=opensearch_datasets_name)))
    collections_index = next(iter(opensearch_client.indices.get_alias(name=opensearch_collections_name)))
    assert _get_number_of_replicas(opensearch_client, datasets_index) == str(
        config.DATASETS_INDEX["settings"]["number_of_replicas"],
    )
    assert _get_number_of_replicas(opensearch_client, collections_index) == str(
        config.COLLECTIONS_INDEX["settings"]["number_of_replicas"],
    )


def test_new_datasets_indices_are_created_with_max_result_window(
    configured_opensearch_client,
    opensearch_datasets_name,
):
    opensearch_client = configured_opensearch_client
    datasets_index = f"{opensearch_datasets_name}-x"
    opensearch_client.indices.create(index=datasets_index)

    settings = opensearch_client.indices.get_settings(index=datasets_index)
    assert settings[datasets_index]["settings"]["index"]["max_result_window"] == str(
        config.DATASETS_INDEX["settings"]["max_result_window"],
    )


def test_index_ckan_logs_warning_when_indexed_count_exceeds_max_result_window(
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
    caplog,
    monkeypatch,
):
    monkeypatch.setitem(config.DATASETS_INDEX["settings"], "max_result_window", 1)
    package_factory()
    package_factory()

    opensearch.index_ckan(index_name=f"{opensearch_datasets_name}-x")

    assert "Number of dataset records indexed 2 was greater than opensearch max_results_window 1" in caplog.text


def test_index_ckan_does_not_log_warning_when_indexed_count_within_max_result_window(
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
    caplog,
    monkeypatch,
):
    monkeypatch.setitem(config.DATASETS_INDEX["settings"], "max_result_window", 2)
    package_factory()
    package_factory()

    opensearch.index_ckan(index_name=f"{opensearch_datasets_name}-x")

    assert "max_results_window" not in caplog.text


@freeze_time("2026-08-28")
def test_index_opensearch_fails_if_ckan_count_exceeds_max_result_window(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_prefix,
    opensearch_collections_name,
    caplog,
    monkeypatch,
):
    monkeypatch.setitem(config.DATASETS_INDEX["settings"], "max_result_window", 1)
    package_factory()
    package_factory()

    result = opensearch.index_opensearch()

    assert result is False
    assert "Count of CKAN datasets (2) exceeded opensearch `max_result_window` (1)." in caplog.text
    assert not configured_opensearch_client.indices.get(index=f"{opensearch_datasets_prefix}*", ignore=[404])
    # Collections are indexed and published before CKAN, so they remain available
    collections_aliases = configured_opensearch_client.indices.get_alias(name=opensearch_collections_name)
    assert list(collections_aliases.keys()) == [f"{opensearch_collections_name}-2026-08-28t00.00.00+00.00"]


@freeze_time("2026-08-28")
def test_index_opensearch_succeeds_if_ckan_count_equals_max_result_window(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
    caplog,
    monkeypatch,
):
    monkeypatch.setitem(config.DATASETS_INDEX["settings"], "max_result_window", 2)
    package_factory()
    package_factory()

    result = opensearch.index_opensearch()

    assert result is True
    assert "exceeded opensearch `max_result_window`" not in caplog.text
    datasets_aliases = configured_opensearch_client.indices.get_alias(name=opensearch_datasets_name)
    assert list(datasets_aliases.keys()) == [f"{opensearch_datasets_name}-2026-08-28t00.00.00+00.00"]


def test_index_opensearch_with_ckan_row_limit(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package_1, _ = package_factory()
    package_2, _ = package_factory()
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch(ckan_row_limit=1)

    opensearch_client.get(index=opensearch_datasets_name, id=str(package_1["id"]))
    with pytest.raises(opensearchpy.exceptions.NotFoundError):
        opensearch_client.get(index=opensearch_datasets_name, id=str(package_2["id"]))


def test_index_opensearch_with_ckan_created_since(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    old_package, _ = package_factory(metadata_created=datetime(2023, 12, 31, 23, 59, 59, tzinfo=UTC))
    new_package, _ = package_factory(metadata_created=datetime(2024, 1, 1, tzinfo=UTC))
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch(ckan_created_since=date(2024, 1, 1))

    opensearch_client.get(index=opensearch_datasets_name, id=str(new_package["id"]))
    with pytest.raises(opensearchpy.exceptions.NotFoundError):
        opensearch_client.get(index=opensearch_datasets_name, id=str(old_package["id"]))


def test_index_ckan_indexes_active_resources(
    package_factory,
    resource_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package_one, _ = package_factory()
    package_two, _ = package_factory()
    support_document = resource_factory(
        package_one["id"],
        id="resource-first",
        name="First resource",
        description="First description",
        url="https://example.com/first.csv",
        format="CSV",
        size=100,
        created=datetime(2026, 3, 4, 5, 6, 7, tzinfo=UTC),
        last_modified=datetime(2026, 2, 3, 4, 5, 6, tzinfo=UTC),
        metadata_modified=datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC),
        extras='{"resource-type": "supporting-document"}',
    )
    data_link = resource_factory(
        package_one["id"],
        id="resource-second",
        name="Second resource",
        created=datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC),
        last_modified=datetime(2026, 4, 5, 6, 7, 8, tzinfo=UTC),
        metadata_modified=datetime(2026, 2, 3, 4, 5, 6, tzinfo=UTC),
        extras='{"resource-type": "data-link"}',
    )
    resource_factory(
        package_one["id"],
        id="resource-inactive",
        state="deleted",
    )
    resource_factory(
        package_two["id"],
        id="resource-only-inactive",
        state="deleted",
    )
    index_name = f"{opensearch_datasets_name}-resources"

    indexed_count = 2
    assert opensearch.index_ckan(index_name=index_name) == indexed_count

    indexed_package = configured_opensearch_client.get(
        index=index_name,
        id=str(package_one["id"]),
    )["_source"]
    assert indexed_package["resources"] == [
        {
            "uuid": support_document["id"],
            "name": support_document["name"],
            "description": support_document["description"],
            "format": support_document["format"],
            "url": support_document["url"],
            "resource_type": "supporting-document",
            "size": support_document["size"],
            "created_at": "2026-03-04T05:06:07",
            "last_modified": "2026-02-03T04:05:06",
            "metadata_modified": "2026-01-02T03:04:05",
        },
        {
            "uuid": data_link["id"],
            "name": data_link["name"],
            "description": data_link["description"],
            "format": data_link["format"],
            "url": data_link["url"],
            "resource_type": "data-link",
            "size": data_link["size"],
            "created_at": "2026-01-02T03:04:05",
            "last_modified": "2026-04-05T06:07:08",
            "metadata_modified": "2026-02-03T04:05:06",
        },
    ]
    assert indexed_package["resources_count"] == 2  # noqa: PLR2004
    assert indexed_package["resources_formats"] == ["CSV"]

    indexed_package_without_active_resources = configured_opensearch_client.get(
        index=index_name,
        id=str(package_two["id"]),
    )["_source"]
    assert indexed_package_without_active_resources["resources"] == []
    assert indexed_package_without_active_resources["resources_formats"] == []


def test_index_ckan_resource_created_falls_back_to_dataset_metadata_created(
    package_factory,
    resource_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory(metadata_created=datetime(2026, 1, 1, tzinfo=UTC))
    resource_factory(package["id"], created=None)
    index_name = f"{opensearch_datasets_name}-resources"

    opensearch.index_ckan(index_name=index_name)

    indexed_package = configured_opensearch_client.get(index=index_name, id=str(package["id"]))["_source"]
    assert indexed_package["resources"][0]["created_at"] == "2026-01-01T00:00:00"


def test_index_ckan_resources_sorted_by_created_descending(
    package_factory,
    resource_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    resource_factory(package["id"], id="resource-oldest", created=datetime(2026, 1, 1, tzinfo=UTC))
    resource_factory(package["id"], id="resource-middle", created=datetime(2026, 2, 1, tzinfo=UTC))
    resource_factory(package["id"], id="resource-newest", created=datetime(2026, 3, 1, tzinfo=UTC))
    index_name = f"{opensearch_datasets_name}-resources"

    opensearch.index_ckan(index_name=index_name)

    resources = configured_opensearch_client.get(index=index_name, id=str(package["id"]))["_source"]["resources"]
    assert [r["uuid"] for r in resources] == ["resource-newest", "resource-middle", "resource-oldest"]


def test_index_ckan_only_maps_resource_format(
    package_factory,
    resource_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    resource_factory(package["id"], id="resource-csv", name="Searchable name", format="CSV")
    index_name = f"{opensearch_datasets_name}-resources"

    opensearch.index_ckan(index_name=index_name)
    configured_opensearch_client.indices.refresh(index=index_name)

    mapping = configured_opensearch_client.indices.get_mapping(index=index_name)[index_name]["mappings"]
    assert list(mapping["properties"]["resources"]["properties"]) == ["format"]

    def _hits(query):
        body = {"query": query}
        return configured_opensearch_client.search(index=index_name, body=body)["hits"]["total"]["value"]

    assert _hits({"term": {"resources.format": "csv"}}) == 1
    assert _hits({"match": {"resources.name": "Searchable"}}) == 0


def test_index_ckan_normalises_resource_format(
    package_factory,
    resource_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    resource_factory(package["id"], id="dotted", format=".csv.")
    resource_factory(package["id"], id="lowercase", format="csv")
    resource_factory(package["id"], id="padded", format=" CSV ")
    resource_factory(package["id"], id="empty", format="")
    index_name = f"{opensearch_datasets_name}-resources"

    opensearch.index_ckan(index_name=index_name)

    indexed = configured_opensearch_client.get(index=index_name, id=str(package["id"]))["_source"]
    formats = {r["uuid"]: r["format"] for r in indexed["resources"]}
    assert formats["dotted"] == "CSV"
    assert formats["lowercase"] == "CSV"
    assert formats["padded"] == "CSV"
    assert formats["empty"] == ""
    assert sorted(indexed["resources_formats"]) == ["", "CSV"]


def test_index_ckan_indexes_unique_resources_formats(
    package_factory,
    resource_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    resource_factory(package["id"], id="csv-one", format="CSV")
    resource_factory(package["id"], id="csv-two", format="csv")
    resource_factory(package["id"], id="json", format="JSON")
    resource_factory(package["id"], id="pdf", format=".pdf")
    index_name = f"{opensearch_datasets_name}-resources"

    opensearch.index_ckan(index_name=index_name)
    configured_opensearch_client.indices.refresh(index=index_name)

    indexed = configured_opensearch_client.get(index=index_name, id=str(package["id"]))["_source"]
    assert sorted(indexed["resources_formats"]) == ["CSV", "JSON", "PDF"]

    def _hits(query):
        body = {"query": query}
        return configured_opensearch_client.search(index=index_name, body=body)["hits"]["total"]["value"]

    assert _hits({"term": {"resources_formats": "JSON"}}) == 1
    assert _hits({"term": {"resources_formats": "XML"}}) == 0


def test_index_ckan_maps_resource_format_aliases(
    package_factory,
    resource_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    package, _ = package_factory()
    resource_factory(package["id"], id="xlsx", format="xlsx")
    resource_factory(package["id"], id="excel", format="Excel")
    resource_factory(package["id"], id="tsv", format=".tsv")
    resource_factory(package["id"], id="webpage", format="Web Page")
    resource_factory(package["id"], id="unknown", format="docx")
    index_name = f"{opensearch_datasets_name}-resources"

    opensearch.index_ckan(index_name=index_name)
    configured_opensearch_client.indices.refresh(index=index_name)

    indexed = configured_opensearch_client.get(index=index_name, id=str(package["id"]))["_source"]
    formats = {r["uuid"]: r["format"] for r in indexed["resources"]}
    assert formats == {
        "xlsx": "XLS",
        "excel": "XLS",
        "tsv": "CSV",
        "webpage": "HTML",
        "unknown": "OTHER",
    }
    assert sorted(indexed["resources_formats"]) == ["CSV", "HTML", "OTHER", "XLS"]

    def _hits(query):
        body = {"query": query}
        return configured_opensearch_client.search(index=index_name, body=body)["hits"]["total"]["value"]

    assert _hits({"term": {"resources_formats": "xls"}}) == 1
    assert _hits({"term": {"resources_formats": "xlsx"}}) == 0


def test_index_opensearch_with_ckan_row_limit_keeps_oldest_packages(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
):
    newest_package, _ = package_factory(metadata_created=datetime(2024, 3, 1, tzinfo=UTC))
    oldest_package, _ = package_factory(metadata_created=datetime(2024, 1, 1, tzinfo=UTC))
    middle_package, _ = package_factory(metadata_created=datetime(2024, 2, 1, tzinfo=UTC))
    opensearch_client = configured_opensearch_client

    opensearch.index_opensearch(ckan_row_limit=2, ckan_created_since=date(2024, 1, 1))

    opensearch_client.indices.refresh(index=opensearch_datasets_name)
    results = opensearch_client.search(
        index=opensearch_datasets_name,
        body={"query": {"match_all": {}}, "sort": [{"created_at": "asc"}]},
    )
    indexed_ids = [hit["_id"] for hit in results["hits"]["hits"]]
    assert indexed_ids == [str(oldest_package["id"]), str(middle_package["id"])]
    assert str(newest_package["id"]) not in indexed_ids


@freeze_time("2026-08-28")
def test_clear_opensearch_clears_successfully(
    collection_factory,
    package_factory,
    configured_opensearch_client,
    opensearch_datasets_name,
    opensearch_datasets_template_name,
    opensearch_collections_name,
    opensearch_collections_template_name,
):
    package_factory()
    opensearch_client = configured_opensearch_client
    opensearch.index_opensearch()

    expected_index_names = [
        opensearch_datasets_name + "-2026-08-28t00.00.00+00.00",
        opensearch_collections_name + "-2026-08-28t00.00.00+00.00",
    ]
    expected_template_names = [opensearch_datasets_template_name, opensearch_collections_template_name]
    all_indices = list(opensearch_client.indices.get(index="*").keys())
    all_templates = [template["name"] for template in opensearch_client.indices.get_index_template()["index_templates"]]
    for index_name in expected_index_names:
        assert index_name in all_indices
    for template_name in expected_template_names:
        assert template_name in all_templates

    opensearch.clear_opensearch()

    all_indices = list(opensearch_client.indices.get(index="*").keys())
    all_templates = [template["name"] for template in opensearch_client.indices.get_index_template()["index_templates"]]
    for index_name in expected_index_names:
        assert index_name not in all_indices
    for template_name in expected_template_names:
        assert template_name not in all_templates


def test_extract_additional_information_includes_all_relevant_keys():
    extras = [
        {"key": "licence", "value": "OGL"},
        {"key": "guid", "value": "abc-123"},
        {"key": "bbox-east-long", "value": "1.0"},
        {"key": "bbox-west-long", "value": "0.0"},
        {"key": "bbox-north-lat", "value": "1.0"},
        {"key": "bbox-south-lat", "value": "0.0"},
        {"key": "spatial-reference-system", "value": "EPSG:4326"},
        {"key": "frequency-of-update", "value": "daily"},
        {"key": "responsible-party", "value": "someone"},
        {"key": "resource-type", "value": "data-link"},
        {"key": "metadata-language", "value": "en"},
        {"key": "harvest_object_id", "value": "harvest-123"},
    ]
    result = opensearch.extract_additional_information(extras)
    result_by_key = {item["key"]: item for item in result}
    for extra in extras:
        assert extra["key"] in result_by_key
        assert result_by_key[extra["key"]]["value"] == extra["value"]


def test_extract_additional_information_filters_non_relevant_keys():
    extras = [
        {"key": "filtered-out-key", "value": "excluded"},
        {"key": "licence", "value": "included"},
    ]
    result = opensearch.extract_additional_information(extras)
    assert not any(item["key"] == "filtered-out-key" for item in result)
    assert {"key": "licence", "value": "included", "type": "string"} in result


def test_extract_additional_information_parses_json_values():
    extras = [
        {"key": "access_constraints", "value": '{"key": "value"}'},
        {"key": "dataset-reference-date", "value": '[{"type": "test", "value": "2026-01-01"}]'},
    ]
    result = opensearch.extract_additional_information(extras)
    assert {"key": "access_constraints", "value": '{"key": "value"}', "type": "json"} in result
    assert {
        "key": "dataset-reference-date",
        "value": '[{"type": "test", "value": "2026-01-01"}]',
        "type": "json",
    } in result


def test_extract_additional_information_uses_raw_value_for_invalid_json():
    extras = [
        {"key": "access_constraints", "value": "invalid-json"},
    ]
    result = opensearch.extract_additional_information(extras)
    assert {"key": "access_constraints", "value": "invalid-json", "type": "json"} in result


def test_extract_additional_information_uses_none_for_invalid_metadata_date():
    extras = [
        {"key": "metadata-date", "value": "invalid-date"},
    ]
    result = opensearch.extract_additional_information(extras)
    assert {"key": "metadata-date", "value": None, "type": "string"} in result


def test_extract_additional_information_returns_harvested_false_when_no_additional_information():
    extras = [
        {"key": "filtered-out-key", "value": "excluded"},
    ]
    result = opensearch.extract_additional_information(extras)
    assert result == []


def test_index_collections_logs_warning_on_errors(mock_bulk_with_error, caplog, collection_factory):
    opensearch.index_collections(index_name="collections-test-2026-01-01t00.00.00+00.00")
    assert "Failed to index 1 collection documents due to errors" in caplog.text


def test_index_ckan_logs_warning_on_failure(failing_bulk_index, caplog, package_factory):
    package_factory()
    result = opensearch.index_ckan(index_name="datasets-test-2026-01-01t00.00.00+00.00")
    assert result == 0
    assert "Failed to index document" in caplog.text


@patch("indexer.opensearch.get_datagovuk_collections", return_value=[])
def test_get_collections_maps_topic_fields(mock_get_collections, collections_with_topics):
    mock_get_collections.return_value = collections_with_topics
    result = list(opensearch.get_collections(index_name="collections-test-2026-01-01t00.00.00+00.00"))
    assert result[0]["_source"]["title"] == "test topic"
    assert result[0]["_source"]["description"] == "Test description"
    assert result[0]["_source"]["description_raw"] == "Test <p>description</p>"
    assert result[0]["_source"]["created_at"] == "2024-06-06T00:00:00Z"
    assert result[0]["_source"]["updated_at"] == "2026-08-28T00:00:00Z"
    assert result[0]["_source"]["collection"] == "collection-name"
    assert result[0]["_source"]["topic_slug"] == "business-and-economy"
    assert result[0]["_source"]["keywords"] == ["economy", "trade"]
    assert result[0]["_source"]["formats"] == ["CSV", "PDF"]


def test_get_ckan_organisations_by_slug_returns_active_organisations(organisation_factory):
    organisation = organisation_factory()
    organisation_factory(state="deleted")
    organisation_factory(is_organization=False, type="group")

    result = opensearch.get_ckan_organisations_by_slug()

    assert result == {
        organisation["name"]: {
            "id": organisation["id"],
            "name": organisation["name"],
            "title": organisation["title"],
        },
    }


def test_get_ckan_organisations_by_slug_returns_empty_dict_when_no_organisations():
    assert opensearch.get_ckan_organisations_by_slug() == {}


@patch("indexer.opensearch.get_datagovuk_collections")
def test_get_collections_includes_organisations(
    mock_get_collections,
    collections_with_topics,
    organisation_factory,
):
    org_1 = organisation_factory()
    org_2 = organisation_factory()
    collections_with_topics[0]["topics"][0]["organisations"] = [org_1["name"], org_2["name"]]
    mock_get_collections.return_value = collections_with_topics

    result = list(opensearch.get_collections(index_name="collections-test-2026-01-01t00.00.00+00.00"))

    assert result[0]["_source"]["organisations"] == [
        {"uuid": org_1["id"], "name": org_1["title"], "slug": org_1["name"]},
        {"uuid": org_2["id"], "name": org_2["title"], "slug": org_2["name"]},
    ]


@patch("indexer.opensearch.get_datagovuk_collections")
def test_get_collections_skips_unknown_organisations(
    mock_get_collections,
    collections_with_topics,
    organisation_factory,
    caplog,
):
    organisation = organisation_factory()
    deleted_organisation = organisation_factory(state="deleted")
    collections_with_topics[0]["topics"][0]["organisations"] = [
        organisation["name"],
        deleted_organisation["name"],
        "does-not-exist",
    ]
    mock_get_collections.return_value = collections_with_topics

    result = list(opensearch.get_collections(index_name="collections-test-2026-01-01t00.00.00+00.00"))

    assert result[0]["_source"]["organisations"] == [
        {"uuid": organisation["id"], "name": organisation["title"], "slug": organisation["name"]},
    ]
    assert f"Unknown organisation '{deleted_organisation['name']}' in collection topic 'test-topic'" in caplog.text
    assert "Unknown organisation 'does-not-exist' in collection topic 'test-topic'" in caplog.text


@patch("indexer.opensearch.get_datagovuk_collections")
def test_get_collections_organisations_empty_when_topic_has_no_organisations(
    mock_get_collections,
    collections_with_topics,
):
    mock_get_collections.return_value = collections_with_topics

    result = list(opensearch.get_collections(index_name="collections-test-2026-01-01t00.00.00+00.00"))

    assert result[0]["_source"]["organisations"] == []


def test_index_collections_filterable_by_organisation_slug(
    collections_with_topics,
    collection_factory,
    organisation_factory,
    configured_opensearch_client,
    opensearch_collections_prefix,
):
    organisation = organisation_factory(name="cabinet-office")
    collections_with_topics[0]["topics"][0]["organisations"] = [organisation["name"]]
    index_name = f"{opensearch_collections_prefix}organisations"

    opensearch.index_collections(index_name=index_name)
    configured_opensearch_client.indices.refresh(index=index_name)

    def _hits(query):
        body = {"query": query}
        return configured_opensearch_client.search(index=index_name, body=body)["hits"]["total"]["value"]

    assert _hits({"term": {"organisations.slug": "cabinet-office"}}) == 1
    assert _hits({"term": {"organisations.slug": "Cabinet-Office"}}) == 1
    assert _hits({"term": {"organisations.slug": "home-office"}}) == 0
    assert _hits({"term": {"organisations.uuid": organisation["id"]}}) == 1


def test_index_collections_filterable_by_topic_keywords_and_formats(
    collection_factory,
    configured_opensearch_client,
    opensearch_collections_prefix,
):
    index_name = f"{opensearch_collections_prefix}filters"

    opensearch.index_collections(index_name=index_name)
    configured_opensearch_client.indices.refresh(index=index_name)

    def _hits(query):
        body = {"query": query}
        return configured_opensearch_client.search(index=index_name, body=body)["hits"]["total"]["value"]

    assert _hits({"term": {"topic_slug": "business-and-economy"}}) == 1
    assert _hits({"term": {"topic_slug": "business"}}) == 0
    assert _hits({"term": {"keywords": "trade"}}) == 1
    assert _hits({"term": {"keywords": "Trade"}}) == 0
    assert _hits({"term": {"formats": "csv"}}) == 1
    assert _hits({"term": {"formats": "PDF"}}) == 1
    assert _hits({"term": {"formats": "xls"}}) == 0


def test_get_async_client_no_opensearch_url_raises_exception():
    old_opensearch_url = config.OPENSEARCH_URL
    config.OPENSEARCH_URL = None
    with pytest.raises(opensearch.BadlyConfiguredError):
        opensearch.get_async_client()
    config.OPENSEARCH_URL = old_opensearch_url


@patch("indexer.opensearch.AsyncOpenSearch")
@patch("indexer.opensearch.AWSV4SignerAsyncAuth")
@patch("indexer.opensearch.boto3.Session")
def test_get_async_client_sets_sigv4_auth(mock_session, mock_auth, mock_async_opensearch, monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")

    mock_credentials = mock_session.return_value.get_credentials.return_value

    async_opensearch_client = opensearch.get_async_client()

    mock_auth.assert_called_once_with(mock_credentials, "eu-west-2")

    mock_async_opensearch.assert_called_once_with(
        hosts=[config.OPENSEARCH_URL],
        http_auth=mock_auth.return_value,
        connection_class=AsyncHttpConnection,
    )
    assert async_opensearch_client == mock_async_opensearch.return_value


@patch("indexer.opensearch.OpenSearch")
@patch("indexer.opensearch.AWSV4SignerAuth")
@patch("indexer.opensearch.boto3.Session")
def test_get_client_sets_sigv4_auth(mock_session, mock_auth, mock_opensearch, monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")

    mock_credentials = mock_session.return_value.get_credentials.return_value

    opensearch_client = opensearch.get_client()

    mock_auth.assert_called_once_with(mock_credentials, "eu-west-2")

    mock_opensearch.assert_called_once_with(
        hosts=[config.OPENSEARCH_URL],
        http_auth=mock_auth.return_value,
        connection_class=RequestsHttpConnection,
    )
    assert opensearch_client == mock_opensearch.return_value


def test_parse_resource_type_returns_value_from_extras():
    extras = '{"resource-type": "supporting-document"}'
    assert opensearch.parse_resource_type(extras) == "supporting-document"


def test_parse_resource_type_defaults_to_data_link_when_key_missing():
    extras = '{"key": "value"}'
    assert opensearch.parse_resource_type(extras) == "data-link"


def test_parse_resource_type_defaults_to_data_link_when_extras_is_none():
    assert opensearch.parse_resource_type(None) == "data-link"


def test_parse_resource_type_defaults_to_data_link_when_extras_is_invalid_json():
    assert opensearch.parse_resource_type("invalid-json") == "data-link"


def test_extract_additional_information_includes_type():
    package_extras = [
        {"key": "metadata-date", "value": "2026-01-01T00:00:00"},
        {"key": "guid", "value": "test"},
        {"key": "access_constraints", "value": '{"test-json": 100}'},
    ]
    additional_information = opensearch.extract_additional_information(package_extras)
    assert additional_information[0]["type"] == "string"
    assert additional_information[1]["type"] == "string"
    assert additional_information[2]["type"] == "json"


@patch("indexer.opensearch.delete_index")
def test_delete_old_indices(
    mock_delete,
    configured_opensearch_client,
    opensearch_collections_name,
    opensearch_datasets_name,
):
    indices = [
        "collections-test-2026-11-27t10.00.00+00.00",
        "collections-test-2026-11-27t11.00.00+00.00",
        "collections-test-2026-11-27t12.00.00+00.00",
        "collections-test-2026-11-27t13.00.00+00.00",
        "datasets-test-2026-11-27t10.00.00+00.00",
        "datasets-test-2026-11-27t11.00.00+00.00",
        "datasets-test-2026-11-27t12.00.00+00.00",
        "datasets-test-2026-11-27t13.00.00+00.00",
        "other-test",
    ]

    opensearch_client = configured_opensearch_client
    for index in indices:
        opensearch_client.indices.create(index=index)

    opensearch.delete_old_indices()
    calls = [
        call("collections-test-2026-11-27t10.00.00+00.00"),
        call("collections-test-2026-11-27t11.00.00+00.00"),
        call("datasets-test-2026-11-27t10.00.00+00.00"),
        call("datasets-test-2026-11-27t11.00.00+00.00"),
    ]
    assert mock_delete.call_count == len(calls)
    mock_delete.assert_has_calls(calls)


@patch("indexer.opensearch.delete_index")
def test_delete_old_indices_but_not_alias(
    mock_delete,
    clear_opensearch,
    configured_opensearch_client,
    opensearch_collections_name,
    opensearch_datasets_name,
):
    indices = [
        "collections-test-2026-11-27t10.00.00+00.00",
        "collections-test-2026-11-27t11.00.00+00.00",
        "collections-test-2026-11-27t12.00.00+00.00",
        "collections-test-2026-11-27t13.00.00+00.00",
        "datasets-test-2026-11-27t10.00.00+00.00",
        "datasets-test-2026-11-27t11.00.00+00.00",
        "datasets-test-2026-11-27t12.00.00+00.00",
        "datasets-test-2026-11-27t13.00.00+00.00",
        "other-test",
    ]

    opensearch_client = configured_opensearch_client
    for index in indices:
        opensearch_client.indices.create(index=index)

    index_with_alias = "collections-test-2026-11-27t11.00.00+00.00"
    opensearch.publish_index(
        index_with_alias,
        index_alias=opensearch_collections_name,
        number_of_replicas=1,
    )

    opensearch.delete_old_indices()
    calls = [
        call("collections-test-2026-11-27t10.00.00+00.00"),
        call("datasets-test-2026-11-27t10.00.00+00.00"),
        call("datasets-test-2026-11-27t11.00.00+00.00"),
    ]
    assert mock_delete.call_count == len(calls)
    mock_delete.assert_has_calls(calls)


@patch("indexer.opensearch.delete_index")
def test_delete_old_indices_works_with_no_index(mock_delete, configured_opensearch_client):
    opensearch.delete_old_indices()

    assert mock_delete.call_count == 0


@patch("indexer.opensearch.delete_index")
def test_delete_old_indices_works_with_single_index(mock_delete, configured_opensearch_client):
    opensearch_client = configured_opensearch_client
    opensearch_client.indices.create(index="collections-test-2026-11-27t10.00.00+00.00")
    opensearch_client.indices.create(index="datasets-test-2026-11-27t10.00.00+00.00")

    opensearch.delete_old_indices()

    assert mock_delete.call_count == 0
