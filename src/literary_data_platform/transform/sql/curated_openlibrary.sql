-- Curated tables of Open Library: a star schema (decisions D24, D25, D51, D52).
--
-- Run by literary_data_platform.transform.load_openlibrary inside the load transaction, in
-- this order: this file, the partitions of reading_log, COPY, and then
-- curated_openlibrary_keys.sql, which adds keys and indexes to the full tables.
--
-- Identifiers are the ones of Open Library: 'OL45804W' is a work, 'OL23919A' an author,
-- 'OL7353617M' an edition.

CREATE SCHEMA IF NOT EXISTS curated;

-- One statement for all the tables, so the foreign keys among them are not in the way. No
-- CASCADE: if something else depends on them, such as a view, the load stops with an error
-- instead of deleting it in silence.
DROP TABLE IF EXISTS
    curated.works,
    curated.authors,
    curated.editions,
    curated.work_authors,
    curated.edition_languages,
    curated.edition_isbns,
    curated.ratings,
    curated.reading_log,
    curated.work_stats;

-- Dimensions -----------------------------------------------------------------------------

CREATE TABLE curated.works (
    work_id     text    NOT NULL,
    title       text,                -- missing in a few works of the source
    subtitle    text,
    first_year  integer,             -- first year among the editions, NULL when in doubt (D47)
    in_period   boolean NOT NULL,    -- an English edition, first year in 1800-1930 (D50)
    has_readers boolean NOT NULL     -- in the ratings or in the reading log (D50)
);

CREATE TABLE curated.authors (
    author_id  text NOT NULL,
    name       text,
    birth_year integer,
    death_year integer
);

CREATE TABLE curated.editions (
    edition_id           text NOT NULL,
    work_id              text NOT NULL,
    title                text,
    subtitle             text,
    publish_year         integer,
    number_of_pages      integer,       -- as in the source, absurd values included
    canonical_edition_id text NOT NULL  -- the same value for all the duplicates (D49)
);

-- Bridges --------------------------------------------------------------------------------

CREATE TABLE curated.work_authors (
    work_id   text    NOT NULL,
    author_id text    NOT NULL,
    position  integer NOT NULL CHECK (position >= 1)  -- order in the source; it can start
                                                      -- after 1, if the first author is not
                                                      -- in the dump
);

CREATE TABLE curated.edition_languages (
    edition_id text NOT NULL,
    language   text NOT NULL            -- MARC code of three letters: 'eng', 'fre', ...
);

CREATE TABLE curated.edition_isbns (
    edition_id text NOT NULL,
    isbn_13    text NOT NULL
);

-- Facts ----------------------------------------------------------------------------------
-- No primary key: the source has no identifier of the event, and two readers can do the
-- same thing on the same day.

CREATE TABLE curated.ratings (
    work_id    text     NOT NULL,
    edition_id text,                    -- NULL: unknown edition, the event keeps its work
    rating     smallint NOT NULL CHECK (rating BETWEEN 1 AND 5),
    date       date     NOT NULL
);

-- One partition for each year (D52), created by the loader up to the year of the snapshot.
-- There is no DEFAULT partition on purpose: a date outside the expected years stops the
-- load, instead of ending in a partition that nobody looks at.
CREATE TABLE curated.reading_log (
    work_id    text NOT NULL,
    edition_id text,
    shelf      text NOT NULL CHECK (
        shelf IN ('Want to Read', 'Currently Reading', 'Already Read', 'Stopped Reading')
    ),
    date       date NOT NULL
) PARTITION BY RANGE (date);

-- Aggregate ------------------------------------------------------------------------------

CREATE TABLE curated.work_stats (
    work_id           text    NOT NULL,
    editions          integer NOT NULL,  -- different editions, duplicates counted once
    ratings           integer NOT NULL,
    average_rating    double precision,  -- NULL without ratings
    want_to_read      integer NOT NULL,
    currently_reading integer NOT NULL,
    already_read      integer NOT NULL,
    stopped_reading   integer NOT NULL
);
