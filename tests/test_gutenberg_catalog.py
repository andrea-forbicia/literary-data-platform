import gzip
from datetime import date

import pandas as pd
import pytest

from literary_data_platform.ingestion.gutenberg import CATALOG_FILE_NAME, catalog_path
from literary_data_platform.transform.gutenberg_catalog import (
    Years,
    build_tables,
    clean_text,
    main,
    parse_author,
    parse_years,
    read_catalog,
    split_list,
    split_title,
    staging_dir,
    write_tables,
)

SNAPSHOT = date(2026, 12, 8)

# Rows copied from the real catalogue of 2026-12-08, shortened where noted.
HEADER = "Text#,Type,Issued,Title,Language,Authors,Subjects,LoCC,Bookshelves\n"
CATALOG_CSV = HEADER + (
    "1,Text,1971-12-01,The Declaration of Independence of the United States of America,en,"
    '"Jefferson, Thomas, 1743-1826","United States -- History -- Revolution, 1775-1783 -- '
    'Sources; United States. Declaration of Independence",E201; JK,"Politics; '
    'American Revolutionary War"\n'
    '2,Text,1972-12-01,"The United States Bill of Rights\nThe Ten Original Amendments",en,'
    ',"Civil rights -- United States -- Sources",JK; KF,"Politics; American Revolutionary War"\n'
    '3,Text,2004-07-01,Fables,"en; fr","Aesop, 620? BCE-564? BCE; '
    'Doré, Gustave, 1832-1883 [Illustrator]; Jefferson, Thomas, 1743-1826 [Editor]",'
    "Fables,PA,\n"
    "4,Sound,2005-01-01,NA,en,Anonymous,,,\n"
)


def write_raw_catalog(data_dir, snapshot=SNAPSHOT, text=CATALOG_CSV):
    path = catalog_path(data_dir, snapshot)
    path.parent.mkdir(parents=True)
    with gzip.open(path, "wt", encoding="utf-8") as file:
        file.write(text)
    return path


@pytest.fixture
def tables(tmp_path):
    return build_tables(read_catalog(write_raw_catalog(tmp_path)))


# --- text helpers ---------------------------------------------------------------------


def test_clean_text_removes_invisible_marks_and_extra_whitespace():
    # Real case: "Gilbert,‏ ‎Sir,‏ active 1290"
    assert clean_text("Gilbert,‏ ‎Sir,‏  active 1290 ") == "Gilbert, Sir, active 1290"


def test_split_list_drops_empties_and_repeats_and_keeps_order():
    assert split_list(" Politics; ;Law;  Politics ") == ["Politics", "Law"]


def test_split_list_of_an_empty_field_is_empty():
    assert split_list("") == []


def test_split_title_moves_the_second_line_to_the_subtitle():
    assert split_title("Lincoln's Gettysburg Address\nGiven November 19, 1863") == (
        "Lincoln's Gettysburg Address",
        "Given November 19, 1863",
    )


def test_split_title_without_subtitle():
    assert split_title("Pride and  Prejudice") == ("Pride and Prejudice", None)


# --- years ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "years"),
    [
        ("1743-1826", Years(1743, 1826, uncertain=False)),
        ("1950-", Years(1950, None, uncertain=False)),  # alive, or death year unknown
        ("-1931", Years(None, 1931, uncertain=False)),  # only the death year
        ("1145?-1204?", Years(1145, 1204, uncertain=True)),
        ("428? BCE-348? BCE", Years(-428, -348, uncertain=True)),  # Plato
        ("100 BCE-44 BCE", Years(-100, -44, uncertain=False)),  # Julius Caesar
    ],
)
def test_parse_years_of_a_range(text, years):
    assert parse_years(text) == years


@pytest.mark.parametrize("text", ["-", "1566", "active 1566", "4th", "Thomas"])
def test_parse_years_rejects_what_is_not_a_range(text):
    assert parse_years(text) is None


# --- authors --------------------------------------------------------------------------


def test_parse_author_with_name_and_years():
    author = parse_author("Jefferson, Thomas, 1743-1826")
    assert author.name == "Jefferson, Thomas"
    assert (author.birth_year, author.death_year) == (1743, 1826)
    assert author.years_text == "1743-1826"
    assert author.role == "Author"
    assert author.key == "Jefferson, Thomas, 1743-1826"


def test_parse_author_moves_the_role_out_of_the_key():
    # The same person as author and as illustrator must be one author.
    illustrator = parse_author("Doré, Gustave, 1832-1883 [Illustrator]")
    assert illustrator.role == "Illustrator"
    assert illustrator.key == parse_author("Doré, Gustave, 1832-1883").key


def test_parse_author_with_a_role_that_contains_a_comma():
    # Real role: "[Author of introduction, etc.]"; the comma must not split the name.
    author = parse_author("Freud, Sigmund, 1856-1939 [Author of introduction, etc.]")
    assert author.role == "Author of introduction, etc."
    assert author.name == "Freud, Sigmund"


def test_parse_author_with_a_title_in_the_name():
    author = parse_author("Ward, Humphry, Mrs., 1851-1920")
    assert author.name == "Ward, Humphry, Mrs."


def test_parse_author_before_christ_with_uncertain_years():
    author = parse_author("Aesop, 620? BCE-564? BCE")
    assert (author.birth_year, author.death_year, author.years_uncertain) == (-620, -564, True)


@pytest.mark.parametrize(
    ("mention", "name", "years_text"),
    [
        ("Homer, active 8th century B.C.", "Homer", "active 8th century B.C."),
        ("Paulinus, active approximately 1170-1180", "Paulinus", "active approximately 1170-1180"),
    ],
)
def test_parse_author_with_only_a_period_keeps_the_text_but_no_years(mention, name, years_text):
    author = parse_author(mention)
    assert (author.name, author.years_text) == (name, years_text)
    assert (author.birth_year, author.death_year) == (None, None)


@pytest.mark.parametrize(
    "mention",
    [
        "Anonymous",
        "Twain, Mark",  # no years: "Mark" is not a year
        "United States. Army. Armored Division, 4th",  # an ordinal, not a year
        "Wu, Chuhou, jin shi 1053",  # a degree and its year, not a life span
    ],
)
def test_parse_author_without_years_keeps_the_whole_name(mention):
    author = parse_author(mention)
    assert author.name == mention
    assert author.years_text is None
    assert (author.birth_year, author.death_year) == (None, None)


def test_parse_author_rejects_an_empty_mention():
    with pytest.raises(ValueError, match="empty"):
        parse_author(" [Editor] ")


# --- tables ---------------------------------------------------------------------------


def test_books_have_typed_columns_and_split_titles(tables):
    books = tables["books"].set_index("ebook_id")
    assert books.loc[1, "issued"] == date(1971, 12, 1)
    assert books.loc[2, "title"] == "The United States Bill of Rights"
    assert books.loc[2, "subtitle"] == "The Ten Original Amendments"
    assert books.loc[1, "locc"] == "E201; JK"


def test_entries_that_are_not_books_are_kept(tables):
    assert tables["books"].set_index("ebook_id").loc[4, "type"] == "Sound"


def test_the_string_na_is_not_a_missing_value(tables):
    # Without keep_default_na=False pandas would read the title "NA" as missing.
    assert tables["books"].set_index("ebook_id").loc[4, "title"] == "NA"


def test_an_author_of_several_books_is_one_row_of_authors(tables):
    authors = tables["authors"]
    assert authors["author_key"].is_unique
    assert (authors["author_key"] == "Jefferson, Thomas, 1743-1826").sum() == 1


def test_book_authors_keep_role_and_position(tables):
    fables = tables["book_authors"].query("ebook_id == 3")
    assert fables["position"].tolist() == [1, 2, 3]
    assert fables["role"].tolist() == ["Author", "Illustrator", "Editor"]


def test_a_book_without_authors_has_no_book_author_rows(tables):
    assert 2 not in set(tables["book_authors"]["ebook_id"])


def test_every_book_author_points_to_an_author(tables):
    assert set(tables["book_authors"]["author_key"]) <= set(tables["authors"]["author_key"])


def test_multi_valued_columns_become_bridge_tables(tables):
    assert tables["book_languages"].query("ebook_id == 3")["language"].tolist() == ["en", "fr"]
    assert tables["book_subjects"].query("ebook_id == 1")["subject"].tolist() == [
        "United States -- History -- Revolution, 1775-1783 -- Sources",
        "United States. Declaration of Independence",
    ]
    assert 3 not in set(tables["book_bookshelves"]["ebook_id"])  # empty field: no rows


def test_years_of_unknown_authors_are_missing_not_zero(tables):
    authors = tables["authors"].set_index("author_key")
    assert pd.isna(authors.loc["Anonymous", "birth_year"])
    assert str(authors["birth_year"].dtype) == "Int64"


def test_duplicate_ebook_ids_stop_the_staging(tmp_path):
    text = HEADER + "1,Text,1971-12-01,A,en,,,,\n1,Text,1971-12-01,B,en,,,,\n"
    with pytest.raises(ValueError, match="duplicate ebook IDs"):
        build_tables(read_catalog(write_raw_catalog(tmp_path, text=text)))


def test_a_renamed_column_stops_the_staging(tmp_path):
    text = HEADER.replace("Authors", "Creators") + "1,Text,1971-12-01,A,en,,,,\n"
    with pytest.raises(ValueError, match="columns missing in the catalogue: Authors"):
        build_tables(read_catalog(write_raw_catalog(tmp_path, text=text)))


def test_a_malformed_date_stops_the_staging(tmp_path):
    text = HEADER + "1,Text,01/12/1971,A,en,,,,\n"
    with pytest.raises(ValueError):
        build_tables(read_catalog(write_raw_catalog(tmp_path, text=text)))


# --- files and command line -----------------------------------------------------------


def test_write_tables_round_trips_types_and_leaves_no_temporary_files(tables, tmp_path):
    folder = tmp_path / "out"
    write_tables(tables, folder)
    assert sorted(p.name for p in folder.iterdir()) == sorted(f"{n}.parquet" for n in tables)
    books = pd.read_parquet(folder / "books.parquet")
    assert books.set_index("ebook_id").loc[1, "issued"] == date(1971, 12, 1)


def test_running_twice_gives_the_same_files(tables, tmp_path):
    folder = tmp_path / "out"
    write_tables(tables, folder)
    first = {p.name: pd.read_parquet(p) for p in folder.iterdir()}
    write_tables(tables, folder)
    for name, table in first.items():
        pd.testing.assert_frame_equal(pd.read_parquet(folder / name), table)


def env(tmp_path, s3_environ) -> dict[str, str]:
    return {"DATA_DIR": str(tmp_path), **s3_environ}


def raw_files(text=CATALOG_CSV) -> dict[str, bytes]:
    return {CATALOG_FILE_NAME: gzip.compress(text.encode())}


@pytest.mark.integration
def test_main_stages_the_latest_snapshot(tmp_path, s3_environ, store_snapshot):
    store_snapshot(date(2026, 11, 8), raw_files(HEADER))
    store_snapshot(SNAPSHOT, raw_files())
    assert main([], environ=env(tmp_path, s3_environ)) == 0
    assert (staging_dir(tmp_path, SNAPSHOT) / "book_authors.parquet").is_file()
    assert not staging_dir(tmp_path, date(2026, 11, 8)).exists()


@pytest.mark.integration
def test_main_does_not_fall_back_on_an_older_complete_snapshot(
    tmp_path, s3_environ, store_snapshot, caplog
):
    store_snapshot(date(2026, 11, 8), raw_files())
    store_snapshot(SNAPSHOT, raw_files(), manifest=False)
    assert main([], environ=env(tmp_path, s3_environ)) == 1
    assert "2026-12-08 has no manifest" in caplog.text
    assert not (tmp_path / "staging").exists()


@pytest.mark.integration
def test_main_fails_without_a_raw_snapshot(tmp_path, s3_environ, caplog):
    assert main([], environ=env(tmp_path, s3_environ)) == 1
    assert "no snapshot" in caplog.text


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ("1,Text,1971-12-01,A,en,,,,\n1,Text,1971-12-01,B,en,,,,\n", "duplicate ebook IDs"),
        ("1,Text,01/12/1971,A,en,,,,\n", "01/12/1971"),
        ("1,Text,,A,en,,,,\n", "without an Issued date"),
    ],
)
@pytest.mark.integration
def test_main_reports_a_rejected_catalogue_and_writes_nothing(
    tmp_path, s3_environ, store_snapshot, caplog, rows, message
):
    store_snapshot(SNAPSHOT, raw_files(HEADER + rows))
    assert main([], environ=env(tmp_path, s3_environ)) == 1
    assert message in caplog.text
    assert not staging_dir(tmp_path, SNAPSHOT).exists()
