"""
Database connection and initialization
"""
import os
from dotenv import load_dotenv
from pathlib import Path

from core import mongo

ROOT_DIR = Path(__file__).parent.parent
load_dotenv(ROOT_DIR / '.env')

client = mongo.client()       # the same pool as api.base
db = client[os.environ['DB_NAME']]
from core.pii_crypto import wrap_database as _wrap_pii
db = _wrap_pii(db)   # same encryption proxy as server.db


def get_db():
    """Get database instance"""
    return db


def get_client():
    """Get MongoDB client"""
    return client
