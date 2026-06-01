"""Repository factory — selects MongoDB or PostgreSQL based on DB_BACKEND env var."""
import os
from dotenv import load_dotenv

load_dotenv()

DB_BACKEND = os.getenv("DB_BACKEND", "mongodb").lower()

if DB_BACKEND == "mongodb":
    from database import mongo_db
    from repositories.mongo_repos import MongoRepos
    repos = MongoRepos(mongo_db)

elif DB_BACKEND == "postgres":
    from database import pg_session_factory
    from repositories.pg_repos import PgRepos
    repos = PgRepos(pg_session_factory)

else:
    raise ValueError(f"Unsupported DB_BACKEND='{DB_BACKEND}'. Use 'mongodb' or 'postgres'.")
