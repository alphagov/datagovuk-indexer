from uuid import UUID

import environ

env = environ.Env()

OPENSEARCH_URL = env("OPENSEARCH_URL", default=None)
DATASETS_INDEX = {
    "name": "datasets",
    "settings": {
        "number_of_shards": 1,
        "number_of_replicas": 1,
        "max_result_window": 100_000,
    },
    "priority": 100,
}
COLLECTIONS_INDEX = {
    "name": "collections",
    "settings": {
        "number_of_shards": 1,
        "number_of_replicas": 1,
    },
    "priority": 100,
}

POSTGRES_DSN = env("POSTGRES_DSN", default=None)
POSTGRES_BATCH_SIZE = env.int("POSTGRES_BATCH_SIZE", default=2000)

OPENSEARCH_MAX_RETRIES = env.int("OPENSEARCH_MAX_RETRIES", default=3)
OPENSEARCH_INITIAL_BACKOFF = env.int("OPENSEARCH_INITIAL_BACKOFF", default=2)
OPENSEARCH_MAX_BACKOFF = env.int("OPENSEARCH_MAX_BACKOFF", default=120)

AWS_RDS_ENDPOINT = env("RDS_ENDPOINT", default=None)
AWS_RDS_USER = env("RDS_USER", default=None)
AWS_RDS_NAME = env("RDS_NAME", default=None)
AWS_RDS_PORT = env.int("RDS_PORT", default=5432)

NAMESPACE_UUID = UUID("4f8407d1-1c14-46ee-a858-36b40467aa7f")
DATAGOVUK_URL = env("DATAGOVUK_URL", default="https://data.gov.uk")
AWS_REGION = env("AWS_REGION", default="eu-west-2")

SENTRY_DSN = env("SENTRY_DSN", default=None)
SENTRY_ENVIRONMENT = env("SENTRY_ENVIRONMENT", default="production")
