import psycopg2
import config

def open_connection():
    return psycopg2.connect(**config.database)

def open_readonly_connection():
    connection = psycopg2.connect(**config.database_readonly)
    connection.set_session(readonly=True, autocommit=False)
    return connection
