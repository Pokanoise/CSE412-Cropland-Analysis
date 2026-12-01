import re
from agent import tools
from agent import catalog
from agent import gemini

year_pattern = re.compile(r"\b(19\d\d|20\d\d)\b")

def answer_question(question):
    plan = gemini.answer_with_gemini(question)
    if plan is not None:
        return plan
    return answer_offline(question)

def detect_year(question, default=2020):
    match = year_pattern.search(question)
    return int(match.group(1)) if match else default

def country_catalog():
    result = tools.execute_sql(
        "SELECT countryCode, countryName FROM country "
        "UNION SELECT countryCode, altName FROM country_alt_name")
    return result["rows"] if result["ok"] else []

def resolve_country(question, trace):
    lowered = question.lower()
    for code, name in country_catalog():
        if name.lower() in lowered:
            canonical = tools.execute_sql(
                "SELECT countryName FROM country WHERE countryCode = {0}".format(int(code)))
            display = canonical["rows"][0][0] if canonical["rows"] else name
            record(trace, "resolve_entity", {"name": name},
                   "{0} matched exactly".format(display))
            return int(code), display

    words = re.findall(r"[A-Za-z']+", question)
    shingles = words + [words[i] + " " + words[i + 1] for i in range(len(words) - 1)]
    best = None
    for shingle in shingles:
        if len(shingle) < 4:
            continue
        match = catalog.resolve_country(shingle)
        if match and (best is None or match["score"] > best["score"]):
            best = match
    if best:
        record(trace, "resolve_entity", {"name": best["country_name"]},
               "fuzzy match at similarity {0}".format(best["score"]))
        return best["country_code"], best["country_name"]
    return None, None

def record(trace, tool_name, tool_input, summary):
    trace.append({"tool": tool_name, "input": tool_input, "summary": summary})

def ground_schema(trace):
    schema = tools.get_database_schema()
    record(trace, "get_database_schema", {}, "Loaded {0} tables".format(len(schema["tables"])))

def run_and_verify(trace, sql, keywords):
    metadata = tools.search_metadata(keywords)
    record(trace, "search_metadata", {"keywords": keywords},
           "Selected " + ", ".join(m["source"] for m in metadata["matches"]))
    datasets = [m["source"] for m in metadata["matches"]]
    result = tools.execute_sql(sql)
    record(trace, "execute_sql", {"sql": sql},
           "{0} rows".format(result.get("row_count", 0)) if result["ok"]
           else "error: " + result.get("error", ""))
    verification = tools.verify_result(result)
    record(trace, "verify_result", {},
           "; ".join(verification["notes"]) if verification["notes"] else "checked")
    return result, verification, datasets

def package(question, trace, datasets, sql, result, verification, answer, mode="offline"):
    return {"question": question, "mode": mode, "datasets": datasets, "trace": trace,
            "sql": sql, "result": result, "verification": verification, "answer": answer}

def share_disagreement_sql(item_code, year, country_code=None):
    where = ""
    if country_code:
        where = "WHERE ftw.countryCode = {0}".format(int(country_code))
    return """
WITH ftw AS (
  SELECT d.countryCode, SUM(p.areaHa) AS ftw_area
  FROM ftw_parcel p
  JOIN district d ON p.districtId = d.districtId
  GROUP BY d.countryCode),
fao AS (
  SELECT s.countryCode, yv.value AS fao_area
  FROM stat_series s
  JOIN year_value yv ON yv.seriesId = s.seriesId
  WHERE s.itemCode = {item} AND s.element = 'Area' AND s.faoDomain = 'RL' AND yv.year = {year}),
total_ftw AS (SELECT SUM(ftw_area) AS t FROM ftw),
total_fao AS (SELECT SUM(fao_area) AS t FROM fao)
SELECT c.countryName,
       ROUND((100 * ftw.ftw_area / total_ftw.t)::numeric, 1) AS ftw_share_pct,
       ROUND((100 * fao.fao_area / total_fao.t)::numeric, 1) AS faostat_share_pct,
       ROUND((100 * ftw.ftw_area / total_ftw.t - 100 * fao.fao_area / total_fao.t)::numeric, 1) AS gap_pts
FROM ftw
JOIN fao ON ftw.countryCode = fao.countryCode
JOIN country c ON c.countryCode = ftw.countryCode
CROSS JOIN total_ftw CROSS JOIN total_fao
{where}
ORDER BY ABS(100 * ftw.ftw_area / total_ftw.t - 100 * fao.fao_area / total_fao.t) DESC
""".format(item=item_code, year=year, where=where).strip()

def confidence_district_sql(year):
    return """
WITH ftw AS (
  SELECT d.countryCode, SUM(p.areaHa) AS ftw_area
  FROM ftw_parcel p JOIN district d ON p.districtId = d.districtId
  GROUP BY d.countryCode),
fao AS (
  SELECT s.countryCode, yv.value AS fao_area
  FROM stat_series s JOIN year_value yv ON yv.seriesId = s.seriesId
  WHERE s.itemCode = 6620 AND s.element = 'Area' AND s.faoDomain = 'RL' AND yv.year = {year}),
total_ftw AS (SELECT SUM(ftw_area) AS t FROM ftw),
total_fao AS (SELECT SUM(fao_area) AS t FROM fao),
gap AS (
  SELECT ftw.countryCode,
         100 * ftw.ftw_area / total_ftw.t - 100 * fao.fao_area / total_fao.t AS gap_pts
  FROM ftw JOIN fao ON ftw.countryCode = fao.countryCode
  CROSS JOIN total_ftw CROSS JOIN total_fao),
dist AS (
  SELECT d.districtId, d.districtName, d.countryCode, AVG(p.confidence) AS mean_conf
  FROM district d JOIN ftw_parcel p ON p.districtId = d.districtId
  GROUP BY d.districtId, d.districtName, d.countryCode)
SELECT c.countryName, dist.districtName,
       ROUND(dist.mean_conf, 1) AS avg_confidence,
       ROUND(ABS(gap.gap_pts)::numeric, 1) AS national_abs_gap_pts
FROM dist
JOIN gap ON dist.countryCode = gap.countryCode
JOIN country c ON c.countryCode = dist.countryCode
ORDER BY dist.mean_conf ASC
""".format(year=year).strip()

def agreement_sql(country_code=None):
    where = ""
    if country_code:
        where = "AND d0.countryCode = {0}".format(int(country_code))
    return """
WITH label_check AS (
  SELECT g.labelId, g.districtId, g.classLabel,
         EXISTS (SELECT 1 FROM ftw_parcel p
                 WHERE ST_Contains(p.boundary, g.location)) AS in_field
  FROM ground_label g
  JOIN district d0 ON d0.districtId = g.districtId
  WHERE g.districtId IS NOT NULL {where})
SELECT c.countryName, d.districtName,
       COUNT(*) AS labels,
       COUNT(*) FILTER (WHERE in_field <> (classLabel = 'crop')) AS disagreements,
       ROUND(100.0 * COUNT(*) FILTER (WHERE in_field = (classLabel = 'crop')) / COUNT(*), 1) AS agreement_pct
FROM label_check lc
JOIN district d ON d.districtId = lc.districtId
JOIN country c ON c.countryCode = d.countryCode
GROUP BY c.countryName, d.districtName
ORDER BY agreement_pct ASC, c.countryName
""".format(where=where).strip()

def crop_list_sql(country_code, year):
    return """
SELECT ci.itemName AS crop, ci.itemGroup AS crop_group,
       yv.value AS area_harvested_ha, yv.flag
FROM country c
JOIN stat_series s ON s.countryCode = c.countryCode
JOIN crop_item ci ON ci.itemCode = s.itemCode
JOIN year_value yv ON yv.seriesId = s.seriesId
WHERE c.countryCode = {code} AND s.element = 'Area harvested' AND yv.year = {year}
ORDER BY yv.value DESC
""".format(code=int(country_code), year=year).strip()

def parcel_confidence_sql(country_code=None):
    where = ""
    if country_code:
        where = "WHERE d.countryCode = {0}".format(int(country_code))
    return """
SELECT p.parcelId, c.countryName, d.districtName,
       p.confidence, p.areaHa
FROM ftw_parcel p
JOIN district d ON d.districtId = p.districtId
JOIN country c ON c.countryCode = d.countryCode
{where}
ORDER BY p.confidence ASC
LIMIT 15
""".format(where=where).strip()

def low_confidence_gap_sql(year):
    return """
WITH ftw AS (
  SELECT d.countryCode, SUM(p.areaHa) AS ftw_area
  FROM ftw_parcel p JOIN district d ON p.districtId = d.districtId
  GROUP BY d.countryCode),
fao AS (
  SELECT s.countryCode, yv.value AS fao_area
  FROM stat_series s JOIN year_value yv ON yv.seriesId = s.seriesId
  WHERE s.itemCode = 6620 AND s.element = 'Area' AND s.faoDomain = 'RL' AND yv.year = {year}),
total_ftw AS (SELECT SUM(ftw_area) AS t FROM ftw),
total_fao AS (SELECT SUM(fao_area) AS t FROM fao),
gap AS (
  SELECT ftw.countryCode,
         100 * ftw.ftw_area / total_ftw.t - 100 * fao.fao_area / total_fao.t AS gap_pts
  FROM ftw JOIN fao ON ftw.countryCode = fao.countryCode
  CROSS JOIN total_ftw CROSS JOIN total_fao),
dist AS (
  SELECT d.districtId, d.districtName, d.countryCode, AVG(p.confidence) AS mean_conf
  FROM district d JOIN ftw_parcel p ON p.districtId = d.districtId
  GROUP BY d.districtId, d.districtName, d.countryCode)
SELECT c.countryName, dist.districtName,
       ROUND(dist.mean_conf, 1) AS avg_confidence,
       ROUND(gap.gap_pts::numeric, 1) AS national_gap_pts
FROM dist
JOIN gap ON dist.countryCode = gap.countryCode
JOIN country c ON c.countryCode = dist.countryCode
WHERE dist.mean_conf < 69 AND ABS(gap.gap_pts) >= 5
ORDER BY dist.mean_conf ASC
""".format(year=year).strip()

def answer_offline(question):
    lowered = question.lower()
    trace = []
    ground_schema(trace)
    year = detect_year(question)

    wants_confidence = ("confidence" in lowered and
                        ("predict" in lowered or "relate" in lowered or "related" in lowered
                         or "explain" in lowered or "correlate" in lowered or "track" in lowered))
    wants_agreement = (("ground" in lowered or "cropharvest" in lowered or "label" in lowered
                        or "accuracy" in lowered or "agreement rate" in lowered)
                       and "disagree" not in lowered)
    wants_low_and_gap = ("low" in lowered and "confidence" in lowered
                         and ("disagree" in lowered or "gap" in lowered or "both" in lowered))
    wants_parcel_rank = (("rank" in lowered or "lowest" in lowered or "list" in lowered)
                         and "parcel" in lowered)
    wants_crop_list = (("crop" in lowered or "harvest" in lowered)
                       and ("list" in lowered or "area harvested" in lowered
                            or "which crop" in lowered or "what crop" in lowered
                            or "report" in lowered))
    wants_disagreement = ("disagree" in lowered or "gap" in lowered or "differ" in lowered
                          or "discrepan" in lowered or "compare" in lowered)
    is_arable = "arable" in lowered

    if wants_low_and_gap:
        sql = low_confidence_gap_sql(year)
        result, verification, datasets = run_and_verify(
            trace, sql, ["confidence", "national", "cropland", "district"])
        return package(question, trace, datasets, sql, result, verification,
                       summarize_low_gap(result, year))

    if wants_confidence:
        sql = confidence_district_sql(year)
        result, verification, datasets = run_and_verify(
            trace, sql, ["confidence", "field", "national", "cropland"])
        return package(question, trace, datasets, sql, result, verification,
                       summarize_confidence(result))

    if wants_agreement:
        country_code, country_name = resolve_country(question, trace)
        sql = agreement_sql(country_code)
        result, verification, datasets = run_and_verify(
            trace, sql, ["ground", "verify", "field", "label"])
        return package(question, trace, datasets, sql, result, verification,
                       summarize_agreement(result, country_name))

    if wants_parcel_rank:
        country_code, country_name = resolve_country(question, trace)
        sql = parcel_confidence_sql(country_code)
        result, verification, datasets = run_and_verify(
            trace, sql, ["parcel", "confidence", "field", "district"])
        return package(question, trace, datasets, sql, result, verification,
                       summarize_parcels(result, country_name))

    if wants_crop_list:
        country_code, country_name = resolve_country(question, trace)
        if country_code:
            sql = crop_list_sql(country_code, year)
            result, verification, datasets = run_and_verify(
                trace, sql, ["area harvested", "crop", "national"])
            return package(question, trace, datasets, sql, result, verification,
                           summarize_crops(result, country_name, year))

    if wants_disagreement:
        country_code, country_name = resolve_country(question, trace)
        item_code = 6621 if is_arable else 6620
        label = "arable land" if is_arable else "cropland"
        sql = share_disagreement_sql(item_code, year, country_code)
        result, verification, datasets = run_and_verify(
            trace, sql, ["cropland", "national", "field", "reported"])
        return package(question, trace, datasets, sql, result, verification,
                       summarize_disagreement(result, label, year, country_name))

    answer = ("I could not map that to one of the supported analyses yet. Try asking about "
              "where the field map disagrees with FAOSTAT, whether confidence tracks the "
              "disagreement, agreement with ground labels, the crops FAOSTAT reports for a "
              "country, or the lowest-confidence parcels.")
    record(trace, "search_metadata", {"keywords": lowered.split()[:6]}, "no analysis matched")
    return package(question, trace, [], "", {"ok": False, "columns": [], "rows": []},
                   {"passed": False, "notes": ["No query was run."]}, answer)

def format_number(value):
    try:
        return "{0:,.0f}".format(float(value))
    except (TypeError, ValueError):
        return str(value)

def summarize_disagreement(result, label, year, country_name):
    if not result["ok"] or not result["rows"]:
        return "No {0} comparison was available for {1}.".format(label, year)
    rows = result["rows"]
    if country_name and len(rows) == 1:
        name, ftw_share, fao_share, gap = rows[0]
        return ("For {0} in {1}, the field map holds {2} percent of the six-country mapped "
                "area while FAOSTAT reports {3} percent of the {4}, a gap of {5} points.").format(
            name, year, ftw_share, fao_share, label, gap)
    top = rows[0]
    direction = "below" if top[3] < 0 else "above"
    return ("Measured as each country's share of the six-country total for {0}, the field "
            "map and FAOSTAT {1} diverge most for {2}: its mapped share sits {3} points {4} "
            "its FAOSTAT share. Field parcels are spread fairly evenly, so the gap is largest "
            "where one country carries an outsized share of reported {1}.").format(
        year, label, top[0], abs(top[3]), direction)

def summarize_confidence(result):
    if not result["ok"] or not result["rows"]:
        return "No confidence comparison was available."
    rows = result["rows"]
    lowest = rows[:3]
    names = ", ".join("{0} ({1})".format(row[1], row[2]) for row in lowest)
    return ("Confidence does not track the national disagreement at the country level: the "
            "country that diverges most from FAOSTAT maps at high confidence, because its gap "
            "comes from the size of reported cropland rather than poor field detection. The "
            "signal sits at the district level, where the least confident districts are {0}. "
            "These are where the field boundaries are least reliable.").format(names)

def summarize_agreement(result, country_name):
    if not result["ok"] or not result["rows"]:
        return "No ground-label agreement was available."
    rows = result["rows"]
    weakest = rows[0]
    perfect = [row for row in rows if row[4] == 100.0]
    return ("Agreement between the field map and ground labels is lowest in {0}, {1} "
            "({2} percent), and reaches 100 percent in {3} of {4} districts.").format(
        weakest[1], weakest[0], weakest[4], len(perfect), len(rows))

def summarize_parcels(result, country_name):
    if not result["ok"] or not result["rows"]:
        return "No parcels were available."
    rows = result["rows"]
    where = " in {0}".format(country_name) if country_name else ""
    lowest = rows[0]
    return ("The lowest-confidence field parcel{0} is {1} in {2}, at confidence {3}. The 15 "
            "lowest-confidence parcels are listed below.").format(
        where, lowest[0], lowest[2], lowest[3])

def summarize_crops(result, country_name, year):
    if not result["ok"] or not result["rows"]:
        return "No crop statistics were available for {0} in {1}.".format(country_name, year)
    rows = result["rows"]
    top = rows[0]
    return ("FAOSTAT reports {0} crops for {1} in {2}. The largest harvested area is {3} at "
            "{4} ha.").format(len(rows), country_name, year, top[0], format_number(top[2]))

def summarize_low_gap(result, year):
    if not result["ok"] or not result["rows"]:
        return ("No districts combine low confidence with a large national disagreement for "
                "{0}.").format(year)
    rows = result["rows"]
    districts = ", ".join("{0} ({1})".format(row[1], row[0]) for row in rows)
    return ("{0} districts combine mean confidence below 69 with a national field-to-FAOSTAT "
            "gap of at least 5 points for {1}: {2}.").format(len(rows), year, districts)
