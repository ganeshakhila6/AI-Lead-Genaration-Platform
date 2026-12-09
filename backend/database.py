
import os
from pymongo import MongoClient
from pymongo.database import Database

_client: MongoClient | None = None
_db: Database | None = None


def connect_to_mongodb() -> Database:
    """Connect to MongoDB and return the configured database."""
    global _client, _db

    uri = os.getenv("MONGODB_URI")
    database_name = os.getenv("MONGODB_DATABASE")

    if not uri:
        raise RuntimeError("MONGODB_URI is missing from environment")

    if not database_name:
        raise RuntimeError("MONGODB_DATABASE is missing from environment")

    try:
        _client = MongoClient(
            uri,
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=5000,
        )

        # Verify that MongoDB is reachable.
        _client.admin.command("ping")

        _db = _client[database_name]

        print(f"MongoDB connected successfully: {database_name}")
        return _db

    except Exception:
        if _client is not None:
            _client.close()

        _client = None
        _db = None
        raise


def get_database() -> Database:
    """Return the active MongoDB database."""
    if _db is None:
        raise RuntimeError("MongoDB is not connected")

    return _db


def close_mongodb_connection() -> None:
    """Close the MongoDB connection."""
    global _client, _db

    if _client is not None:
        _client.close()

    _client = None
    _db = None
    print("MongoDB connection closed")
