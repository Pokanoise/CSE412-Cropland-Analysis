from agent import db

def load_catalog():
    connection = db.open_connection()
    try:
        cursor = connection.cursor()
        cursor.execute(
            "SELECT sourceName, mappedTables, description, spatialCoverage, units, sourceUrl "
            "FROM dataset_catalog ORDER BY datasetId")
        rows = cursor.fetchall()
    finally:
        connection.close()
    catalog = []
    for source_name, mapped_tables, description, coverage, units, url in rows:
        catalog.append({
            "source": source_name,
            "tables": [part.strip() for part in mapped_tables.split(",")],
            "description": description,
            "coverage": coverage,
            "units": units,
            "url": url,
        })
    return catalog

def search(keywords):
    terms = [term.strip().lower() for term in keywords if term.strip()]
    catalog = load_catalog()
    scored = []
    for entry in catalog:
        haystack = (entry["source"] + " " + " ".join(entry["tables"]) + " "
                    + entry["description"]).lower()
        hits = sum(1 for term in terms if term in haystack)
        if hits:
            scored.append((hits, entry))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [entry for _, entry in scored]

def find(description):
    matches = search(description.lower().split())
    return matches[0] if matches else None

def resolve_country(name):
    connection = db.open_connection()
    try:
        cursor = connection.cursor()
        cursor.execute("""
            SELECT countryCode, countryName, score FROM (
                SELECT c.countryCode, c.countryName,
                       similarity(c.countryName, %s) AS score
                FROM country c
                UNION ALL
                SELECT a.countryCode, c.countryName,
                       similarity(a.altName, %s) AS score
                FROM country_alt_name a
                JOIN country c ON c.countryCode = a.countryCode
            ) matches
            ORDER BY score DESC
            LIMIT 1;
        """, (name, name))
        row = cursor.fetchone()
    finally:
        connection.close()
    if row and row[2] is not None and float(row[2]) >= 0.3:
        return {"country_code": row[0], "country_name": row[1], "score": round(float(row[2]), 2)}
    return None
