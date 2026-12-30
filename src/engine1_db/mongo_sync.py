"""Engine 1: keeps a live copy of the shop's data in MongoDB.

SQLite stays the main database, because it enforces the foreign-key and CHECK rules.
MongoDB mirrors it, so every add, edit and delete in the app also shows up in MongoDB.
The sync is one-way (SQLite -> MongoDB). Password hashes are never copied.

If pymongo is not installed or MongoDB is not running, the app keeps working normally and
only prints one warning. To push everything once by hand:  python engine1_db/mongo_sync.py
"""
import os, sqlite3, sys, time

TABLES = ["users", "products", "customers", "credit_transactions", "payments", "sales", "sale_items"]
URI = os.environ.get("MONGO_URI", "mongodb://localhost:27017")
DB_NAME = os.environ.get("MONGO_DB", "business_companion")

_db = None            # connected MongoDB database (or a stand-in used by the tests)
_retry_after = 0.0    # after a failed connection, wait 30 seconds before trying again
_warned = False
_cache = {}           # what MongoDB already has: table -> {id: document}


def _connect():
    global _db, _retry_after, _warned
    if _db is not None:
        return _db
    if time.time() < _retry_after:
        return None
    try:
        from pymongo import MongoClient
        client = MongoClient(URI, serverSelectionTimeoutMS=800)
        client.admin.command("ping")
        _db = client[DB_NAME]
        print(f"[MongoDB] connected. Mirroring data to '{DB_NAME}'.")
        return _db
    except Exception as e:
        _retry_after = time.time() + 30
        if not _warned:
            hint = "run: pip install pymongo" if isinstance(e, ImportError) else "is MongoDB running?"
            print(f"[MongoDB] not connected ({hint}). The app works normally; data is saved in SQLite only.")
            _warned = True
        return None


def _read(con, table):
    docs = {}
    for r in con.execute(f"SELECT * FROM {table}"):
        d = dict(r)
        d["_id"] = d.pop("id")          # MongoDB's key is the same number as the SQLite id
        d.pop("password_hash", None)    # never copy passwords
        docs[d["_id"]] = d
    return docs


def sync_all(sqlite_path):
    """Make MongoDB match SQLite. Only changed rows are sent. Returns row counts, or None if MongoDB is unreachable."""
    mongo = _connect()
    if mongo is None:
        return None
    con = sqlite3.connect(sqlite_path)
    con.row_factory = sqlite3.Row
    counts = {}
    try:
        for table in TABLES:
            new, old, coll = _read(con, table), _cache.get(table), mongo[table]
            for _id, doc in new.items():
                if old is None or old.get(_id) != doc:
                    coll.replace_one({"_id": _id}, doc, upsert=True)      # add or edit
            if old is None:
                coll.delete_many({"_id": {"$nin": list(new)}})            # first sync: clear stale documents
            else:
                for _id in old:
                    if _id not in new:
                        coll.delete_one({"_id": _id})                     # removed in the app
            _cache[table] = new
            counts[table] = len(new)
    finally:
        con.close()
    return counts


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "business.db")
    result = sync_all(path)
    print("Synced to MongoDB:" if result else "Could not reach MongoDB. Is it running?", result or "")
