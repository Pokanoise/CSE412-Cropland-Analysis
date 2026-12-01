import re
import psycopg2
import config
from agent import db
from agent import catalog

writing_keywords = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|copy|"
    r"vacuum|analyze|reindex|comment|call|do|merge)\b",
    re.IGNORECASE)

def get_database_schema():
    column_query = """
        SELECT c.table_name, c.column_name, c.data_type, c.is_nullable
        FROM information_schema.columns c
        JOIN information_schema.tables t
          ON t.table_name = c.table_name AND t.table_schema = c.table_schema
        WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE'
          AND c.table_name <> 'spatial_ref_sys'
        ORDER BY c.table_name, c.ordinal_position;
    """
    primary_key_query = """
        SELECT tc.table_name, kcu.column_name
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON tc.constraint_name = kcu.constraint_name
        WHERE tc.constraint_type = 'PRIMARY KEY' AND tc.table_schema = 'public';
    """
    foreign_key_query = """
        SELECT tc.table_name, kcu.column_name,
               ccu.table_name AS references_table, ccu.column_name AS references_column
        FROM information_schema.table_constraints tc
        JOIN information_schema.key_column_usage kcu
          ON tc.constraint_name = kcu.constraint_name
        JOIN information_schema.constraint_column_usage ccu
          ON tc.constraint_name = ccu.constraint_name
        WHERE tc.constraint_type = 'FOREIGN KEY' AND tc.table_schema = 'public';
    """
    geometry_query = """
        SELECT f_table_name, f_geometry_column, type, srid
        FROM geometry_columns WHERE f_table_schema = 'public';
    """
    connection = db.open_connection()
    try:
        cursor = connection.cursor()
        cursor.execute(column_query)
        column_data = cursor.fetchall()
        cursor.execute(primary_key_query)
        primary_key_data = cursor.fetchall()
        cursor.execute(foreign_key_query)
        foreign_key_data = cursor.fetchall()
        cursor.execute(geometry_query)
        geometry_data = cursor.fetchall()
    finally:
        connection.close()

    geometry_info = {}
    for table_name, column_name, geometry_type, srid in geometry_data:
        geometry_info[(table_name, column_name)] = "geometry({0}, {1})".format(geometry_type, srid)

    tables = {}
    order = []
    for table_name, column_name, data_type, is_nullable in column_data:
        if table_name not in tables:
            tables[table_name] = {"name": table_name, "columns": [],
                                  "primary_key": [], "foreign_keys": []}
            order.append(table_name)
        column_type = geometry_info.get((table_name, column_name), data_type)
        tables[table_name]["columns"].append(
            {"name": column_name, "type": column_type, "nullable": is_nullable == "YES"})

    for table_name, column_name in primary_key_data:
        if table_name in tables:
            tables[table_name]["primary_key"].append(column_name)

    for table_name, column_name, references_table, references_column in foreign_key_data:
        if table_name in tables:
            tables[table_name]["foreign_keys"].append(
                {"column": column_name, "references_table": references_table,
                 "references_column": references_column})

    return {"tables": [tables[name] for name in order]}

def schema_to_text(schema):
    lines = []
    for table in schema["tables"]:
        column_parts = ["{0} {1}".format(c["name"], c["type"]) for c in table["columns"]]
        lines.append("{0}({1})".format(table["name"], ", ".join(column_parts)))
        if table["primary_key"]:
            lines.append("  primary key: " + ", ".join(table["primary_key"]))
        for foreign_key in table["foreign_keys"]:
            lines.append("  {0} references {1}.{2}".format(
                foreign_key["column"], foreign_key["references_table"],
                foreign_key["references_column"]))
    return "\n".join(lines)

def search_metadata(keywords):
    if isinstance(keywords, str):
        keywords = keywords.split()
    matches = catalog.search(keywords)
    return {"keywords": keywords,
            "matches": [{"source": m["source"], "tables": m["tables"],
                         "description": m["description"]} for m in matches]}

def find_dataset(description):
    match = catalog.find(description)
    if not match:
        return {"description": description, "match": None}
    return {"description": description,
            "match": {"source": match["source"], "tables": match["tables"],
                      "description": match["description"]}}

def resolve_entity(name):
    match = catalog.resolve_country(name)
    return {"name": name, "match": match}

def execute_sql(query):
    cleaned = query.strip().rstrip(";").strip()
    if not cleaned:
        return {"ok": False, "error": "Empty query.", "columns": [], "rows": []}

    lowered = cleaned.lower()
    if not (lowered.startswith("select") or lowered.startswith("with")):
        return {"ok": False, "error": "Only SELECT queries are allowed.",
                "columns": [], "rows": []}
    if ";" in cleaned:
        return {"ok": False, "error": "Only a single statement is allowed.",
                "columns": [], "rows": []}
    if writing_keywords.search(cleaned):
        return {"ok": False, "error": "Query contains a forbidden write keyword.",
                "columns": [], "rows": []}

    connection = db.open_readonly_connection()
    try:
        cursor = connection.cursor()
        cursor.execute("SET statement_timeout = %s;", (config.statement_timeout_ms,))
        cursor.execute(cleaned)
        columns = [description[0] for description in cursor.description]
        rows = cursor.fetchmany(config.max_result_rows + 1)
        truncated = len(rows) > config.max_result_rows
        rows = rows[:config.max_result_rows]
        normalized = [[to_plain(value) for value in row] for row in rows]
        connection.rollback()
        return {"ok": True, "columns": columns, "rows": normalized,
                "row_count": len(normalized), "truncated": truncated, "sql": cleaned}
    except psycopg2.Error as error:
        connection.rollback()
        return {"ok": False, "error": str(error).strip(), "columns": [], "rows": [],
                "sql": cleaned}
    finally:
        connection.close()

def to_plain(value):
    from decimal import Decimal
    if isinstance(value, Decimal):
        return float(value)
    return value

def verify_result(result, checks=None):
    notes = []
    passed = True

    if not result.get("ok", False):
        return {"passed": False, "notes": ["Query did not run, nothing to verify."]}

    columns = result.get("columns", [])
    rows = result.get("rows", [])

    if not rows:
        notes.append("Result is empty; the question may not match any data.")

    column_index = {name.lower(): position for position, name in enumerate(columns)}

    def check_range(column_name, low, high, label):
        nonlocal passed
        position = column_index[column_name]
        for row in rows:
            value = row[position]
            if isinstance(value, (int, float)):
                if value < low or value > high:
                    passed = False
                    notes.append("{0} out of range in {1}: {2}".format(label, column_name, value))
                    break

    for name in column_index:
        if "confidence" in name or "conf" in name:
            check_range(name, 0.0, 100.0, "Confidence")
        if "agreement" in name and "pct" in name:
            check_range(name, 0.0, 100.0, "Agreement percentage")
        if name.endswith("ha") or "area" in name:
            check_range(name, 0.0, float("inf"), "Area")

    if checks:
        for check in checks:
            column_name = check.get("column", "").lower()
            if column_name in column_index:
                check_range(column_name, check.get("min", float("-inf")),
                            check.get("max", float("inf")), check.get("label", "Value"))

    if passed and rows:
        notes.append("All checked values are within their expected ranges.")

    return {"passed": passed, "notes": notes}

def integrity_checks():
    connection = db.open_connection()
    results = []
    try:
        cursor = connection.cursor()

        cursor.execute("""
            SELECT
              COUNT(*) FILTER (WHERE p.districtId IS NOT NULL) AS with_district,
              COUNT(*) FILTER (WHERE p.districtId IS NOT NULL AND (d.districtId IS NULL
                     OR NOT ST_Within(p.boundary, d.boundary))) AS mismatches,
              COUNT(*) FILTER (WHERE p.districtId IS NULL) AS outside
            FROM ftw_parcel p
            LEFT JOIN district d ON d.districtId = p.districtId;
        """)
        with_district, mismatches, outside = cursor.fetchone()
        results.append({
            "check": "district foreign key vs spatial join",
            "detail": "{0} parcels checked, {1} mismatches, {2} outside all districts".format(
                with_district, mismatches, outside),
            "passed": mismatches == 0})

        cursor.execute("""
            SELECT MAX(ABS(areaHa - ST_Area(boundary::geography) / 10000)
                       / NULLIF(areaHa, 0)) * 100
            FROM ftw_parcel;
        """)
        largest = cursor.fetchone()[0] or 0.0
        results.append({
            "check": "stored area vs recomputed area",
            "detail": "largest difference {0:.4f} percent".format(float(largest)),
            "passed": float(largest) < 1.0})

        cursor.execute("""
            SELECT COUNT(*) FROM (
              SELECT s.seriesId, MAX(yv.year) AS latest
              FROM stat_series s JOIN year_value yv ON yv.seriesId = s.seriesId
              GROUP BY s.seriesId) q
            WHERE latest < 2022;
        """)
        stale = cursor.fetchone()[0]
        results.append({
            "check": "series missing the latest year",
            "detail": "{0} series end before 2022".format(stale),
            "passed": True})
    finally:
        connection.close()
    return {"checks": results}
