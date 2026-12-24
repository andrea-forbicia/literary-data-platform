"""Tests of the PostgreSQL load.

Unit tests need no database. The integration tests (marked ``integration``) need the
PostgreSQL of ``make up``: each one runs in a temporary database created for it and
dropped afterwards, so the real ``staging`` tables are never touched. Without a
reachable server (for example in CI) they are skipped.
"""

import gzip
import re
from datetime import date

import pandas as pd
import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from literary_data_platform.ingestion.gutenberg import catalog_path
from literary_data_platform.transform.gutenberg_catalog import (
    build_tables,
    read_catalog,
    staging_dir,
    write_tables,
)
from literary_data_platform.transform.load_gutenberg import (
    TABLES,
    LoadError,
    count_rows,
    latest_staging_snapshot,
    load_tables,
    main,
    rag_needs_reload,
    read_ddl,
    read_staging,
    rows,
)

SNAPSHOT = date(2026, 12, 8)

# Three entries of the real catalogue, shortened: authors with and without years, a
# role, an entry without authors, BCE years.
CATALOG_CSV = (
    "Text#,Type,Issued,Title,Language,Authors,Subjects,LoCC,Bookshelves\n"
    '1,Text,1971-12-01,The Declaration of Independence,en,"Jefferson, Thomas, 1743-1826",'
    '"United States -- History",E201; JK,Politics\n'
    '2,Text,1972-12-01,"The United States Bill of Rights\nThe Ten Original Amendments",en,,'
    ",JK,\n"
    '3,Text,2004-07-01,Fables,"en; fr","Aesop, 620? BCE-564? BCE; Anonymous [Editor]",'
    "Fables,PA,\n"
)


def staging_tables(tmp_path) -> dict[str, pd.DataFrame]:
    """The catalogue tables of the catalogue tests, plus one text for book 1."""
    path = catalog_path(tmp_path, SNAPSHOT)
    path.parent.mkdir(parents=True)
    with gzip.open(path, "wt", encoding="utf-8") as file:
        file.write(CATALOG_CSV)
    tables = build_tables(read_catalog(path))
    text = "We hold these truths to be self-evident."
    tables["texts"] = pd.DataFrame(
        {
            "ebook_id": [1],
            "source_file": ["1-0.txt"],
            "encoding": ["utf-8-sig"],
            "had_bom": [False],
            "had_crlf": [False],
            "header_chars_removed": [47],
            "footer_chars_removed": [46],
            "chars": [len(text)],
            "text": [text],
        }
    )
    return tables


# --- unit tests -----------------------------------------------------------------------


def test_the_ddl_creates_exactly_the_tables_that_are_loaded():
    created = re.findall(r"CREATE TABLE staging\.(\w+)", read_ddl())
    assert sorted(created) == sorted(TABLES.values())


def test_parents_are_loaded_before_the_tables_that_reference_them():
    order = list(TABLES.values())
    for child, parents in re.findall(
        r"CREATE TABLE staging\.(\w+) \((.*?)\n\);", read_ddl(), flags=re.DOTALL
    ):
        for parent in re.findall(r"REFERENCES staging\.(\w+)", parents):
            assert order.index(parent) < order.index(child), (child, parent)


def test_rows_turn_missing_values_into_none_and_numpy_into_python():
    frame = pd.DataFrame(
        {"year": pd.array([1743, None], dtype="Int64"), "name": ["Jefferson", None]}
    )
    result = list(rows(frame, ["name", "year"]))
    assert result == [("Jefferson", 1743), (None, None)]
    assert type(result[0][1]) is int  # not numpy.int64, which psycopg cannot send


def test_read_staging_names_the_missing_files(tmp_path):
    with pytest.raises(Exception, match="missing staging files .*texts"):
        read_staging(tmp_path)


def test_latest_staging_snapshot_does_not_fall_back_on_an_older_complete_one(tmp_path):
    tables = staging_tables(tmp_path / "raw_input")
    write_tables(tables, staging_dir(tmp_path, date(2026, 11, 8)))
    write_tables({"books": tables["books"]}, staging_dir(tmp_path, SNAPSHOT))  # partial
    assert latest_staging_snapshot(tmp_path) == SNAPSHOT


def test_latest_staging_snapshot_ignores_folders_without_staging_files(tmp_path):
    write_tables(staging_tables(tmp_path / "raw_input"), staging_dir(tmp_path, SNAPSHOT))
    staging_dir(tmp_path, date(2026, 12, 15)).mkdir(parents=True)
    (staging_dir(tmp_path, date(2026, 12, 15)) / "notes.txt").write_text("not a table")
    assert latest_staging_snapshot(tmp_path) == SNAPSHOT


def test_main_rejects_a_catalogue_snapshot_without_texts(tmp_path, caplog):
    # A new catalogue staged on a day without texts: the texts stay in the older
    # snapshot. The load must stop, not load the older catalogue in silence.
    tables = staging_tables(tmp_path / "raw_input")
    write_tables(tables, staging_dir(tmp_path, SNAPSHOT))
    catalogue_only = {name: table for name, table in tables.items() if name != "texts"}
    write_tables(catalogue_only, staging_dir(tmp_path, date(2026, 12, 15)))
    environ = {
        "DATA_DIR": str(tmp_path),
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": "5432",
        "POSTGRES_USER": "nobody",
        "POSTGRES_PASSWORD": "unused",
        "POSTGRES_DB": "unused",
    }
    assert main([], environ=environ) == 1
    assert "2026-12-15: texts" in caplog.text
    assert "make gutenberg-texts" in caplog.text


def test_main_fails_without_postgres_settings(tmp_path, caplog):
    assert main([], environ={"DATA_DIR": str(tmp_path)}) == 1
    assert "POSTGRES_HOST is not set" in caplog.text


# --- integration tests ----------------------------------------------------------------


def env_for(conninfo: str, data_dir) -> dict[str, str]:
    params = conninfo_to_dict(conninfo)
    return {
        "DATA_DIR": str(data_dir),
        "POSTGRES_HOST": str(params["host"]),
        "POSTGRES_PORT": str(params["port"]),
        "POSTGRES_USER": str(params["user"]),
        "POSTGRES_PASSWORD": str(params["password"]),
        "POSTGRES_DB": str(params["dbname"]),
    }


@pytest.mark.integration
def test_load_fills_every_table_with_its_rows(test_db, tmp_path):
    tables = staging_tables(tmp_path)
    with psycopg.connect(test_db) as connection:
        load_tables(connection, tables)
        counts = count_rows(connection)
    assert counts == {TABLES[name]: len(frame) for name, frame in tables.items()}


@pytest.mark.integration
def test_types_and_nulls_survive_the_load(test_db, tmp_path):
    with psycopg.connect(test_db) as connection:
        load_tables(connection, staging_tables(tmp_path))
        issued, subtitle = connection.execute(
            "SELECT issued, subtitle FROM staging.gutenberg_books WHERE ebook_id = 1"
        ).fetchone()
        birth, death = connection.execute(
            "SELECT birth_year, death_year FROM staging.gutenberg_authors "
            "WHERE author_key = 'Aesop, 620? BCE-564? BCE'"
        ).fetchone()
        anonymous_birth = connection.execute(
            "SELECT birth_year FROM staging.gutenberg_authors WHERE author_key = 'Anonymous'"
        ).fetchone()
    assert (issued, subtitle) == (date(1971, 12, 1), None)
    assert (birth, death) == (-620, -564)
    assert anonymous_birth == (None,)


@pytest.mark.integration
def test_loading_twice_gives_the_same_counts(test_db, tmp_path):
    tables = staging_tables(tmp_path)
    with psycopg.connect(test_db) as connection:
        load_tables(connection, tables)
        first = count_rows(connection)
        load_tables(connection, tables)
        assert count_rows(connection) == first


@pytest.mark.integration
def test_a_broken_foreign_key_rolls_back_everything(test_db, tmp_path):
    tables = staging_tables(tmp_path)
    with psycopg.connect(test_db) as connection:
        load_tables(connection, tables)
        before = count_rows(connection)

        broken = dict(tables)
        broken["texts"] = tables["texts"].assign(ebook_id=[999])  # no such book
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            load_tables(connection, broken)

        # The failed run dropped and recreated the tables inside its transaction:
        # the rollback brought back the previous tables with all their rows.
        assert count_rows(connection) == before


@pytest.mark.integration
def test_a_check_constraint_rejects_impossible_years(test_db, tmp_path):
    tables = staging_tables(tmp_path)
    tables["authors"] = tables["authors"].assign(birth_year=2000, death_year=1900)
    with psycopg.connect(test_db) as connection, pytest.raises(psycopg.errors.CheckViolation):
        load_tables(connection, tables)


@pytest.mark.integration
def test_a_column_missing_from_the_parquet_is_reported(test_db, tmp_path):
    tables = staging_tables(tmp_path)
    tables["books"] = tables["books"].drop(columns="locc")
    with psycopg.connect(test_db) as connection, pytest.raises(LoadError, match="locc"):
        load_tables(connection, tables)


@pytest.mark.integration
def test_main_loads_the_latest_staging_snapshot(test_db, tmp_path):
    write_tables(staging_tables(tmp_path / "raw_input"), staging_dir(tmp_path, SNAPSHOT))
    assert main([], environ=env_for(test_db, tmp_path)) == 0
    with psycopg.connect(test_db) as connection:
        assert count_rows(connection)["gutenberg_texts"] == 1


@pytest.mark.integration
def test_top_english_authors_counts_a_bilingual_book_once(test_db, tmp_path):
    from importlib import resources

    query = (
        resources.files("literary_data_platform.transform")
        .joinpath("sql/queries/top_english_authors.sql")
        .read_text(encoding="utf-8")
    )
    with psycopg.connect(test_db) as connection:
        load_tables(connection, staging_tables(tmp_path))
        result = connection.execute(query).fetchall()
    # Book 3 is in English and French: Aesop counts it once. "Anonymous" is only an
    # editor there, and a placeholder anyway; book 2 has no authors.
    assert result == [
        ("Aesop", -620, -564, 1),
        ("Jefferson, Thomas", 1743, 1826, 1),
    ]


@pytest.mark.integration
def test_a_reload_of_the_staging_reports_the_rag_as_stale(test_db, tmp_path):
    tables = staging_tables(tmp_path)
    with psycopg.connect(test_db) as connection:
        load_tables(connection, tables)
        assert not rag_needs_reload(connection)  # no RAG yet: nothing to reload
        connection.execute("CREATE SCHEMA rag")
        connection.execute(
            "CREATE TABLE rag.chunks (ebook_id integer REFERENCES staging.gutenberg_texts)"
        )
        assert not rag_needs_reload(connection)
        load_tables(connection, tables)  # CASCADE drops the foreign key
        assert rag_needs_reload(connection)
