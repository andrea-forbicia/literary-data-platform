-- Keys and indexes of the curated tables, added after COPY (decision D52).
--
-- Building an index once on a full table sorts the rows a single time; keeping it up to date
-- during COPY would look for the right place of every row, one by one. The same goes for the
-- foreign keys: one join for each key, instead of one lookup for each row.

-- Primary keys. PostgreSQL builds an index for each of them.
ALTER TABLE curated.works ADD PRIMARY KEY (work_id);
ALTER TABLE curated.authors ADD PRIMARY KEY (author_id);
ALTER TABLE curated.editions ADD PRIMARY KEY (edition_id);
ALTER TABLE curated.work_authors ADD PRIMARY KEY (work_id, author_id);
ALTER TABLE curated.edition_languages ADD PRIMARY KEY (edition_id, language);
ALTER TABLE curated.edition_isbns ADD PRIMARY KEY (edition_id, isbn_13);
ALTER TABLE curated.work_stats ADD PRIMARY KEY (work_id);

-- PostgreSQL does not index a foreign key by itself, and these are the columns the queries
-- join on. work_authors needs the second one because its primary key starts with work_id: it
-- finds the authors of a work, not the works of an author.
CREATE INDEX editions_work_id ON curated.editions (work_id);
CREATE INDEX work_authors_author_id ON curated.work_authors (author_id);
CREATE INDEX ratings_work_id ON curated.ratings (work_id);
-- On a partitioned table: one index for each partition.
CREATE INDEX reading_log_work_id ON curated.reading_log (work_id);

-- Foreign keys: every identifier must exist in its dimension.
ALTER TABLE curated.editions
    ADD FOREIGN KEY (work_id) REFERENCES curated.works;
ALTER TABLE curated.work_authors
    ADD FOREIGN KEY (work_id) REFERENCES curated.works,
    ADD FOREIGN KEY (author_id) REFERENCES curated.authors;
ALTER TABLE curated.edition_languages
    ADD FOREIGN KEY (edition_id) REFERENCES curated.editions;
ALTER TABLE curated.edition_isbns
    ADD FOREIGN KEY (edition_id) REFERENCES curated.editions;
ALTER TABLE curated.ratings
    ADD FOREIGN KEY (work_id) REFERENCES curated.works,
    ADD FOREIGN KEY (edition_id) REFERENCES curated.editions;
ALTER TABLE curated.reading_log
    ADD FOREIGN KEY (work_id) REFERENCES curated.works,
    ADD FOREIGN KEY (edition_id) REFERENCES curated.editions;
ALTER TABLE curated.work_stats
    ADD FOREIGN KEY (work_id) REFERENCES curated.works;
