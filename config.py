import os

database = {
    "host": os.environ.get("PGHOST", "localhost"),
    "port": os.environ.get("PGPORT", "5432"),
    "dbname": os.environ.get("PGDATABASE", "cropland"),
    "user": os.environ.get("PGUSER", "cropland"),
    "password": os.environ.get("PGPASSWORD", "cropland"),
}

database_readonly = dict(database)
database_readonly["user"] = os.environ.get("PG_RO_USER", "cropland_ro")
database_readonly["password"] = os.environ.get("PG_RO_PASSWORD", "readonly")

statement_timeout_ms = int(os.environ.get("SQL_TIMEOUT_MS", "8000"))
max_result_rows = int(os.environ.get("MAX_ROWS", "500"))

gemini_api_key = os.environ.get("GEMINI_API_KEY", "")
gemini_model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
gemini_endpoint = "https://generativelanguage.googleapis.com/v1beta/models"
