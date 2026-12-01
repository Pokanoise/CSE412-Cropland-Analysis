# Cropland Analysis Agent Database

A natural-language agent for cropland analysis. You ask a question in plain English, and
the agent reads the database schema, resolves any country name, searches the dataset
catalog to decide which sources it needs, writes a single SQL query (with PostGIS where the
question is spatial), runs it against PostgreSQL through a read-only sandbox, verifies the
result, and explains the answer. The language model plans and calls tools; PostgreSQL
computes every number.

## Architecture

```
User question
    -> agent (Gemini, or the offline planner when no key is set)
        -> get_database_schema      read tables, keys, foreign keys and geometry SRIDs
        -> resolve_entity           map a country name to its record with fuzzy matching
        -> search_metadata          choose datasets from the DATASET_CATALOG table
        -> execute_sql              run one read-only SELECT on PostgreSQL + PostGIS
        -> verify_result            range and emptiness checks
    -> plain-English answer, the SQL, the result table, and the steps taken
```

The four datasets behind the schema are Fields of the World (model field parcels with a
confidence score from 0 to 100), FAOSTAT (national statistics), geoBoundaries (country and
district polygons, the spatial key), and CropHarvest (crop and non-crop ground labels).

## Tools

- `get_database_schema()` returns every table with its columns, primary key, foreign keys
  and geometry SRIDs, so the generated SQL refers to real objects.
- `resolve_entity(name)` maps a possibly misspelled country name to its record using
  pg_trgm trigram similarity, so "Ivory Cost" resolves to Cote d'Ivoire.
- `search_metadata(keywords)` and `find_dataset(description)` read the DATASET_CATALOG table
  to decide which sources and tables a question needs.
- `execute_sql(query)` runs one SELECT through a read-only role, in a read-only transaction,
  with a statement timeout and a row cap. It rejects anything that is not a single SELECT.
- `verify_result(result)` checks for empty output and for values outside their allowed
  ranges (confidence 0 to 100, non-negative area, agreement percentage 0 to 100).

## Setup

You need PostgreSQL 14 or newer with PostGIS, and Python 3.10 or newer.

1. Install Python packages:

   ```
   pip install -r requirements.txt
   ```

2. Create the database, roles and extensions, and load the data:

   ```
   ./setup_database.sh
   ```

   To build the data from the schema and loader instead of the dump:

   ```
   psql -U cropland -d cropland -f sql/schema.sql
   python load_sample_data.py
   ```

3. Copy `.env.example` to `.env` and set your connection values. To let Gemini plan the
   queries, put a key in `GEMINI_API_KEY`. With no key the offline planner runs and the
   application still answers every supported question.

## Run

```
export $(grep -v '^#' .env | xargs)
python app.py
```

Open http://localhost:8000 and ask a question, or click one of the examples.

## Example questions

- Where does the FTW cropland map most disagree with FAOSTAT's reported cropland area, by
  country?
- Does model confidence predict the disagreement with FAOSTAT?
- Compare the field map against CropHarvest ground labels and report the agreement rate.
- List the crops FAOSTAT reports for Kenya in 2020 with area harvested.
- Rank FTW parcels in Nigeria by lowest confidence.
- Find districts where confidence is low and FTW and FAOSTAT disagree.

## Files

```
app.py                 Flask application
config.py              configuration from the environment
agent/db.py            full-access and read-only connections
agent/catalog.py       DATASET_CATALOG search and pg_trgm country resolution
agent/tools.py         the tools, plus the three integrity checks
agent/planner.py       offline planner and answer composition
agent/gemini.py        Gemini function-calling loop
templates/index.html   page
static/style.css       styles
static/app.js          client
sql/schema.sql         schema
sql/cropland_dump.sql  schema plus data
load_sample_data.py    load the data
setup_database.sh      create database, load data, grant read-only access
```
