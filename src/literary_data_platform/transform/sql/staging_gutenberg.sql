-- Staging tables of Project Gutenberg (decisions D20, D21, D24, D25).
--
-- Run by literary_data_platform.transform.load_gutenberg inside the load transaction:
-- the tables are dropped and recreated, then filled with COPY. PostgreSQL DDL is
-- transactional, so if anything fails the whole run rolls back and the previous tables
-- and rows are still there.
--
-- Staging mirrors the source, cleaned and typed: no business rules. Keys and checks
-- below are what must be true of every load; a load that breaks one is rejected.

-- pgvector is created by the Compose init script, but only on an empty volume:
-- repeating it here makes a database created another way work too.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE SCHEMA IF NOT EXISTS staging;

-- Children first is not needed with CASCADE, but listing every table makes the drop
-- explicit: only these tables are touched.
DROP TABLE IF EXISTS
    staging.gutenberg_texts,
    staging.gutenberg_book_bookshelves,
    staging.gutenberg_book_subjects,
    staging.gutenberg_book_languages,
    staging.gutenberg_book_authors,
    staging.gutenberg_authors,
    staging.gutenberg_books
    CASCADE;

-- One row per catalogue entry, books and not (type 'Sound', 'Dataset', ...).
CREATE TABLE staging.gutenberg_books (
    ebook_id integer PRIMARY KEY,      -- Text# of the catalogue
    type     text    NOT NULL,
    issued   date    NOT NULL,         -- release date on Project Gutenberg
    title    text    NOT NULL,
    subtitle text,                     -- second line of the catalogue title, if any
    locc     text                      -- Library of Congress classes, raw "E201; JK"
);

-- One row per distinct author: name and years, without the role (D20).
CREATE TABLE staging.gutenberg_authors (
    author_key      text    PRIMARY KEY,  -- "Jefferson, Thomas, 1743-1826"
    name            text    NOT NULL,     -- "Jefferson, Thomas"
    years_text      text,                 -- "1743-1826", "active 1566", or NULL
    birth_year      integer,              -- negative before Christ
    death_year      integer,
    years_uncertain boolean NOT NULL,     -- a "?" on either year
    CHECK (birth_year <= death_year)      -- NULL on either side passes
);

-- Bridge book <-> author. The role belongs to the pair: one person can be the author
-- of a book and the illustrator of another, or both in the same book.
CREATE TABLE staging.gutenberg_book_authors (
    ebook_id   integer NOT NULL REFERENCES staging.gutenberg_books,
    position   integer NOT NULL CHECK (position >= 1),  -- order in the catalogue, 1 = first
    author_key text    NOT NULL REFERENCES staging.gutenberg_authors,
    role       text    NOT NULL,                        -- 'Author' when none was given
    PRIMARY KEY (ebook_id, position)
);

CREATE TABLE staging.gutenberg_book_languages (
    ebook_id integer NOT NULL REFERENCES staging.gutenberg_books,
    language text    NOT NULL,         -- code as in the catalogue: 'en', 'fr', ...
    PRIMARY KEY (ebook_id, language)
);

CREATE TABLE staging.gutenberg_book_subjects (
    ebook_id integer NOT NULL REFERENCES staging.gutenberg_books,
    subject  text    NOT NULL,
    PRIMARY KEY (ebook_id, subject)
);

CREATE TABLE staging.gutenberg_book_bookshelves (
    ebook_id  integer NOT NULL REFERENCES staging.gutenberg_books,
    bookshelf text    NOT NULL,
    PRIMARY KEY (ebook_id, bookshelf)
);

-- Text of the RAG books between the START and END markers, with how it was cleaned.
CREATE TABLE staging.gutenberg_texts (
    ebook_id             integer PRIMARY KEY REFERENCES staging.gutenberg_books,
    source_file          text    NOT NULL,    -- raw file name, "1342-0.txt"
    encoding             text    NOT NULL,    -- 'utf-8-sig', 'cp1252' or 'ascii'
    had_bom              boolean NOT NULL,
    had_crlf             boolean NOT NULL,
    header_chars_removed integer NOT NULL CHECK (header_chars_removed >= 0),
    footer_chars_removed integer NOT NULL CHECK (footer_chars_removed >= 0),
    chars                integer NOT NULL CHECK (chars > 0),
    text                 text    NOT NULL,
    CHECK (chars = length(text))
);
