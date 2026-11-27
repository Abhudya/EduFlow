import os
from mysql.connector import pooling

_db_pool = None


def get_db():
    """Return a pooled MySQL connection."""
    global _db_pool
    if _db_pool is None:
        _db_pool = pooling.MySQLConnectionPool(
            pool_name="eduflow_pool",
            pool_size=int(os.environ.get("DB_POOL_SIZE", 5)),
            host=os.environ.get("DB_HOST", "localhost"),
            port=int(os.environ.get("DB_PORT", 3306)),
            user=os.environ.get("DB_USER", "root"),
            password=os.environ.get("DB_PASSWORD", ""),
            database=os.environ.get("DB_NAME", "eduflow"),
        )
    return _db_pool.get_connection()
