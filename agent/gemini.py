import json
import urllib.request
import config
from agent import tools

tool_declarations = [
    {"name": "get_database_schema",
     "description": "Return all tables with columns, primary keys, foreign keys and geometry SRIDs.",
     "parameters": {"type": "object", "properties": {}}},
    {"name": "resolve_entity",
     "description": "Map a possibly misspelled country name to its record with fuzzy matching.",
     "parameters": {"type": "object",
                    "properties": {"name": {"type": "string"}},
                    "required": ["name"]}},
    {"name": "search_metadata",
     "description": "Search the DATASET_CATALOG table by keywords to decide which sources to use.",
     "parameters": {"type": "object",
                    "properties": {"keywords": {"type": "string",
                                                "description": "Space-separated keywords."}},
                    "required": ["keywords"]}},
    {"name": "find_dataset",
     "description": "Return the single most relevant dataset for a free-text description.",
     "parameters": {"type": "object",
                    "properties": {"description": {"type": "string"}},
                    "required": ["description"]}},
    {"name": "execute_sql",
     "description": "Run one read-only SELECT against PostgreSQL and return columns and rows.",
     "parameters": {"type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"]}},
    {"name": "verify_result",
     "description": "Check a result for empty output and out-of-range values before reporting.",
     "parameters": {"type": "object", "properties": {}}},
]

system_instruction = (
    "You are a cropland analysis agent that answers questions about cropland by querying a "
    "PostgreSQL database with PostGIS. You never invent numbers. You first read the schema, "
    "resolve any country name with resolve_entity, search the dataset catalog to choose "
    "sources, write one SELECT and run it with execute_sql, call verify_result, then explain "
    "the answer in plain English. The data covers Kenya, Rwanda, Nigeria, Cote d'Ivoire, "
    "India and France. Country keys are integer M49 codes (countryCode). FTW_PARCEL carries "
    "confidence from 0 to 100 and areaHa; FAOSTAT cropland is itemCode 6620 with element "
    "'Area' and faoDomain 'RL' in STAT_SERIES joined to YEAR_VALUE; ground labels use "
    "classLabel 'crop' or 'non_crop'. Parcels and labels link to a district through a "
    "districtId foreign key set by a spatial join, and districts link to a country. Use "
    "ST_Contains and geography area functions for spatial work. Keep SQL to a single statement."
)

def answer_with_gemini(question):
    if not config.gemini_api_key:
        return None
    try:
        return run_loop(question)
    except Exception:
        return None

def post(payload):
    url = "{0}/{1}:generateContent?key={2}".format(
        config.gemini_endpoint, config.gemini_model, config.gemini_api_key)
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))

def call_tool(name, arguments):
    if name == "get_database_schema":
        schema = tools.get_database_schema()
        return {"schema": tools.schema_to_text(schema)}, "Loaded {0} tables".format(
            len(schema["tables"]))
    if name == "resolve_entity":
        output = tools.resolve_entity(arguments.get("name", ""))
        found = output["match"]["country_name"] if output["match"] else "no match"
        return output, "Resolved to " + found
    if name == "search_metadata":
        output = tools.search_metadata(arguments.get("keywords", ""))
        return output, "Selected " + ", ".join(m["source"] for m in output["matches"])
    if name == "find_dataset":
        output = tools.find_dataset(arguments.get("description", ""))
        source = output["match"]["source"] if output["match"] else "none"
        return output, "Chose " + source
    if name == "execute_sql":
        output = tools.execute_sql(arguments.get("query", ""))
        summary = "{0} rows".format(output.get("row_count", 0)) if output["ok"] \
            else "error: " + output.get("error", "")
        return output, summary
    if name == "verify_result":
        return {"note": "call verify in-process"}, "verify requested"
    return {"error": "unknown tool"}, "unknown tool"

def run_loop(question):
    contents = [{"role": "user", "parts": [{"text": question}]}]
    trace = []
    datasets = []
    last_sql = ""
    last_result = {"ok": False, "columns": [], "rows": []}
    last_verification = {"passed": False, "notes": []}

    for _ in range(8):
        payload = {
            "systemInstruction": {"parts": [{"text": system_instruction}]},
            "contents": contents,
            "tools": [{"functionDeclarations": tool_declarations}],
        }
        response = post(payload)
        candidate = response["candidates"][0]
        parts = candidate["content"].get("parts", [])
        function_call = None
        text_reply = None
        for part in parts:
            if "functionCall" in part:
                function_call = part["functionCall"]
            if "text" in part:
                text_reply = part["text"]

        if function_call is None:
            return {"question": question, "mode": "gemini", "datasets": datasets,
                    "trace": trace, "sql": last_sql, "result": last_result,
                    "verification": last_verification,
                    "answer": text_reply or "No answer produced."}

        name = function_call["name"]
        arguments = function_call.get("args", {})
        output, summary = call_tool(name, arguments)

        if name == "verify_result":
            output = tools.verify_result(last_result)
            last_verification = output
            summary = "; ".join(output["notes"]) if output["notes"] else "checked"
        if name == "execute_sql" and output.get("ok"):
            last_sql = output.get("sql", arguments.get("query", ""))
            last_result = output
        if name in ("search_metadata", "find_dataset"):
            found = output.get("matches") or ([output["match"]] if output.get("match") else [])
            for entry in found:
                if entry and entry.get("source") and entry["source"] not in datasets:
                    datasets.append(entry["source"])

        trace.append({"tool": name, "input": arguments, "summary": summary})
        contents.append({"role": "model", "parts": [{"functionCall": function_call}]})
        contents.append({"role": "user",
                         "parts": [{"functionResponse": {"name": name,
                                                         "response": {"result": output}}}]})

    return {"question": question, "mode": "gemini", "datasets": datasets, "trace": trace,
            "sql": last_sql, "result": last_result, "verification": last_verification,
            "answer": "Stopped after the step limit without a final answer."}
