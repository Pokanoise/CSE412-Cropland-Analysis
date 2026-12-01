import os
import random
import psycopg2
from psycopg2.extras import execute_values

random.seed(412)

connection_params = {
    "host": os.environ.get("PGHOST", "localhost"),
    "port": os.environ.get("PGPORT", "5432"),
    "dbname": os.environ.get("PGDATABASE", "cropland"),
    "user": os.environ.get("PGUSER", "cropland"),
    "password": os.environ.get("PGPASSWORD", "cropland"),
}

countries = [
    {"code": 404, "name": "Kenya", "iso3": "KEN", "prefix": "ken",
     "box": (34.0, -4.7, 41.9, 5.0), "alt": ["Republic of Kenya"], "cropland": 2600,
     "districts": [
         ("KEN-ADM1-01", "Nakuru", 82, "perfect"),
         ("KEN-ADM1-02", "Uasin Gishu", 85, "perfect"),
         ("KEN-ADM1-03", "Trans Nzoia", 78, "high")]},
    {"code": 646, "name": "Rwanda", "iso3": "RWA", "prefix": "rwa",
     "box": (28.8, -2.9, 30.9, -1.0), "alt": ["Republic of Rwanda"], "cropland": 600,
     "districts": [
         ("RWA-ADM1-01", "Northern Province", 52, "half"),
         ("RWA-ADM1-02", "Eastern Province", 74, "high"),
         ("RWA-ADM1-03", "Southern Province", 76, "high")]},
    {"code": 566, "name": "Nigeria", "iso3": "NGA", "prefix": "nga",
     "box": (2.7, 4.3, 14.7, 13.9), "alt": ["Federal Republic of Nigeria"], "cropland": 16400,
     "districts": [
         ("NGA-ADM1-01", "Benue", 45, "half"),
         ("NGA-ADM1-02", "Kaduna", 40, "half"),
         ("NGA-ADM1-03", "Kano", 72, "high")]},
    {"code": 384, "name": "Cote d'Ivoire", "iso3": "CIV", "prefix": "civ",
     "box": (-8.6, 4.3, -2.5, 10.7), "alt": ["Ivory Coast", "Republic of Cote d'Ivoire"],
     "cropland": 3300,
     "districts": [
         ("CIV-ADM1-01", "Bas-Sassandra", 57, "half"),
         ("CIV-ADM1-02", "Lacs", 75, "high"),
         ("CIV-ADM1-03", "Savanes", 73, "high")]},
    {"code": 356, "name": "India", "iso3": "IND", "prefix": "ind",
     "box": (68.1, 8.1, 97.4, 35.5), "alt": ["Republic of India", "Bharat"], "cropland": 69600,
     "districts": [
         ("IND-ADM1-01", "Maharashtra", 80, "high"),
         ("IND-ADM1-02", "Uttar Pradesh", 83, "high"),
         ("IND-ADM1-03", "Punjab", 88, "perfect")]},
    {"code": 250, "name": "France", "iso3": "FRA", "prefix": "fra",
     "box": (-4.8, 42.3, 8.2, 51.1), "alt": ["French Republic"], "cropland": 7600,
     "districts": [
         ("FRA-ADM1-01", "Bretagne", 86, "perfect"),
         ("FRA-ADM1-02", "Grand Est", 84, "perfect"),
         ("FRA-ADM1-03", "Occitanie", 82, "perfect")]},
]

crop_items = [
    (6620, "Cropland", "Land"),
    (6621, "Arable land", "Land"),
    (56, "Maize (corn)", "Cereals"),
    (15, "Wheat", "Cereals"),
    (27, "Rice", "Cereals"),
    (83, "Sorghum", "Cereals"),
    (176, "Beans, dry", "Pulses"),
    (116, "Potatoes", "Roots and tubers"),
    (236, "Soybeans", "Oilcrops"),
    (125, "Cassava", "Roots and tubers"),
    (44, "Barley", "Cereals"),
    (489, "Plantains", "Fruit"),
]

harvest_items = [56, 15, 27, 83, 176, 116, 236]

kenya_2020 = {56: 2233975.00, 176: 1185531.00, 83: 215312.00, 15: 139088.00,
              27: 64200.00, 116: 41850.00, 236: 9120.00}

dataset_catalog = [
    (1, "Fields of the World", "FTW_PARCEL",
     "Model-derived agricultural field boundary polygons, each with a confidence score and "
     "computed area in hectares. The satellite field map used in every comparison.",
     "Global sample", 2016, 2023, "polygons, hectares, confidence 0 to 100",
     "CC-BY-4.0", "https://source.coop/ftw/global-data"),
    (2, "FAOSTAT", "CROP_ITEM, STAT_SERIES, YEAR_VALUE",
     "National agricultural statistics: cropland and arable land from the RL domain and "
     "area harvested from the QCL domain, by country, item, element and year.",
     "National", 1961, 2023, "hectares and 1000 hectares",
     "CC-BY-4.0", "https://www.fao.org/faostat"),
    (3, "geoBoundaries", "COUNTRY, COUNTRY_ALT_NAME, DISTRICT",
     "Administrative boundary polygons for countries (ADM0) and districts (ADM1), used as "
     "the spatial key that joins field parcels and ground labels to national statistics.",
     "Global", None, None, "polygons",
     "ODbL / CC-BY", "https://www.geoboundaries.org"),
    (4, "CropHarvest", "GROUND_LABEL, GROUND_LABEL_SOURCE",
     "Labeled crop and non-crop ground reference points used to verify the field map and "
     "as a second cropland reference.",
     "Global sample", 2016, 2022, "labeled points",
     "CC-BY-4.0", "https://github.com/nasaharvest/cropharvest"),
]

label_sources_pool = ["CropHarvest", "GeoWiki", "field survey", "LACO-Wiki"]
crop_types = ["maize", "wheat", "rice", "sorghum", "beans", "potato", "soybean"]
flags_pool = ["A", "A", "A", "E", "T"]
years = [2018, 2019, 2020, 2021, 2022]

def rect_multipolygon(lon0, lat0, lon1, lat1):
    ring = "{0} {1}, {2} {1}, {2} {3}, {0} {3}, {0} {1}".format(lon0, lat0, lon1, lat1)
    return "MULTIPOLYGON((({0})))".format(ring)

def square_polygon(center_lon, center_lat, half):
    left = center_lon - half
    right = center_lon + half
    bottom = center_lat - half
    top = center_lat + half
    ring = "{0} {1}, {2} {1}, {2} {3}, {0} {3}, {0} {1}".format(left, bottom, right, top)
    return "POLYGON(({0}))".format(ring)

def point_text(lon, lat):
    return "POINT({0} {1})".format(lon, lat)

def outside_point(strip_lon0, strip_lon1, lat0, lat1):
    return (random.uniform(strip_lon0 + 0.1, strip_lon1 - 0.1),
            random.uniform(lat0 + 0.15, lat1 - 0.15))

def make_labels(tier, parcels, strip_lon0, strip_lon1, lat0, lat1):
    plan = {
        "perfect": [("crop", True)] * 4 + [("non_crop", False)] * 2,
        "high": [("crop", True)] * 3 + [("non_crop", False)] * 2 + [("crop", False)],
        "half": [("crop", True)] * 3 + [("non_crop", True)] * 3,
    }[tier]
    labels = []
    for class_label, inside in plan:
        if inside and parcels:
            lon, lat = random.choice(parcels)
        else:
            lon, lat = outside_point(strip_lon0, strip_lon1, lat0, lat1)
        crop_type = random.choice(crop_types) if class_label == "crop" else None
        labels.append((class_label, crop_type, lon, lat))
    return labels

connection = psycopg2.connect(**connection_params)
connection.autocommit = False
cursor = connection.cursor()

cursor.execute("""
    TRUNCATE ground_label_source, country_alt_name, year_value, stat_series,
             ground_label, ftw_parcel, district, crop_item, country,
             dataset_catalog RESTART IDENTITY CASCADE;
""")

execute_values(cursor,
    "INSERT INTO crop_item (itemCode, itemName, itemGroup) VALUES %s",
    crop_items)

execute_values(cursor,
    "INSERT INTO dataset_catalog (datasetId, sourceName, mappedTables, description, "
    "spatialCoverage, yearStart, yearEnd, units, license, sourceUrl) VALUES %s",
    dataset_catalog)

country_rows = []
alt_rows = []
district_rows = []
parcel_rows = []
label_rows = []
label_source_rows = []

parcel_counter = {}
label_id = 1

for country in countries:
    lon0, lat0, lon1, lat1 = country["box"]
    country_rows.append((country["code"], country["name"], country["iso3"],
                         rect_multipolygon(lon0, lat0, lon1, lat1)))
    for alt in country["alt"]:
        alt_rows.append((country["code"], alt))

    strip_width = (lon1 - lon0) / 3.0
    parcel_counter[country["prefix"]] = 0

    for index, (district_id, district_name, mean_conf, tier) in enumerate(country["districts"]):
        strip_lon0 = lon0 + index * strip_width
        strip_lon1 = strip_lon0 + strip_width
        district_rows.append((district_id, district_name,
                              rect_multipolygon(strip_lon0, lat0, strip_lon1, lat1),
                              country["code"]))

        district_parcels = []
        for _ in range(8):
            center_lon = random.uniform(strip_lon0 + 0.08, strip_lon1 - 0.08)
            center_lat = random.uniform(lat0 + 0.12, lat1 - 0.12)
            half = random.uniform(0.004, 0.011)
            confidence = round(min(99.0, max(5.0, random.gauss(mean_conf, 5.0))), 2)
            parcel_counter[country["prefix"]] += 1
            parcel_id = "ftw-{0}-{1:06d}".format(country["prefix"],
                                                 parcel_counter[country["prefix"]])
            wkt = square_polygon(center_lon, center_lat, half)
            parcel_rows.append((parcel_id, wkt, confidence, wkt))
            district_parcels.append((center_lon, center_lat))

        for class_label, crop_type, lon, lat in make_labels(tier, district_parcels,
                                                            strip_lon0, strip_lon1, lat0, lat1):
            sample_year = random.choice(years)
            label_rows.append((label_id, point_text(lon, lat), class_label, crop_type,
                               sample_year))
            for source in random.sample(label_sources_pool, random.randint(1, 2)):
                label_source_rows.append((label_id, source))
            label_id += 1

away_lon = -32.0
for position in range(4):
    center_lon = away_lon + position * 0.5
    center_lat = -29.0
    half = 0.01
    parcel_id = "ftw-out-{0:06d}".format(position + 1)
    wkt = square_polygon(center_lon, center_lat, half)
    parcel_rows.append((parcel_id, wkt, round(random.uniform(40, 80), 2), wkt))

for position in range(2):
    lon = away_lon + position * 0.5
    lat = -29.5
    label_rows.append((label_id, point_text(lon, lat), "non_crop", None,
                       random.choice(years)))
    label_source_rows.append((label_id, "CropHarvest"))
    label_id += 1

execute_values(cursor,
    "INSERT INTO country (countryCode, countryName, isoA3, boundary) VALUES %s",
    country_rows,
    template="(%s, %s, %s, ST_GeomFromText(%s, 4326))")

execute_values(cursor,
    "INSERT INTO country_alt_name (countryCode, altName) VALUES %s",
    alt_rows)

execute_values(cursor,
    "INSERT INTO district (districtId, districtName, boundary, countryCode) VALUES %s",
    district_rows,
    template="(%s, %s, ST_GeomFromText(%s, 4326), %s)")

execute_values(cursor,
    "INSERT INTO ftw_parcel (parcelId, boundary, confidence, areaHa) VALUES %s",
    parcel_rows,
    template="(%s, ST_GeomFromText(%s, 4326), %s, "
             "ROUND((ST_Area(ST_GeomFromText(%s, 4326)::geography) / 10000)::numeric, 4))")

execute_values(cursor,
    "INSERT INTO ground_label (labelId, location, classLabel, cropType, sampleYear) VALUES %s",
    label_rows,
    template="(%s, ST_GeomFromText(%s, 4326), %s, %s, %s)")

execute_values(cursor,
    "INSERT INTO ground_label_source (labelId, labelSource) VALUES %s",
    label_source_rows)

cursor.execute("""
    UPDATE ftw_parcel p SET districtId = d.districtId
    FROM district d WHERE ST_Within(p.boundary, d.boundary);
""")
cursor.execute("""
    UPDATE ground_label g SET districtId = d.districtId
    FROM district d WHERE ST_Within(g.location, d.boundary);
""")

connection.commit()

series_rows = []
year_rows = []
series_id = 1

for country in countries:
    cropland_2020 = float(country["cropland"])
    arable_2020 = cropland_2020 * 0.82

    for item_code, target in [(6620, cropland_2020), (6621, arable_2020)]:
        series_rows.append((series_id, "Area", "1000 ha", "RL", country["code"], item_code))
        for year in years:
            scale = 1.0 + (year - 2020) * 0.01
            year_rows.append((series_id, year, round(target * scale, 2),
                              random.choice(flags_pool)))
        series_id += 1

    for item_code in harvest_items:
        if country["code"] == 404:
            base = kenya_2020[item_code]
        else:
            base = cropland_2020 * 1000.0 * random.uniform(0.03, 0.18)
        series_rows.append((series_id, "Area harvested", "ha", "QCL",
                            country["code"], item_code))
        last_year = years
        if country["code"] == 250 and item_code == 236:
            last_year = [2018, 2019, 2020, 2021]
        for year in last_year:
            scale = 1.0 + (year - 2020) * 0.02 + random.uniform(-0.02, 0.02)
            flag = "E" if (item_code == 83 and country["code"] == 404 and year == 2020) else random.choice(flags_pool)
            year_rows.append((series_id, year, round(base * scale, 2), flag))
        series_id += 1

execute_values(cursor,
    "INSERT INTO stat_series (seriesId, element, unit, faoDomain, countryCode, itemCode) "
    "VALUES %s",
    series_rows)

execute_values(cursor,
    "INSERT INTO year_value (seriesId, year, value, flag) VALUES %s",
    year_rows)

cursor.execute("SELECT setval(pg_get_serial_sequence('stat_series', 'seriesid'), %s);",
               (series_id,))

connection.commit()

for table in ["country", "country_alt_name", "district", "ftw_parcel", "ground_label",
              "ground_label_source", "crop_item", "stat_series", "year_value",
              "dataset_catalog"]:
    cursor.execute("SELECT count(*) FROM " + table + ";")
    print("{0}: {1}".format(table, cursor.fetchone()[0]))

cursor.execute("SELECT count(*) FROM ftw_parcel WHERE districtId IS NULL;")
print("parcels outside any district:", cursor.fetchone()[0])

cursor.close()
connection.close()
