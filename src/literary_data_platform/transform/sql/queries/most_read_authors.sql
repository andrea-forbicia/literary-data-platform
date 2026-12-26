-- The 10 authors with the most readings on Open Library (step 2.10).
--
-- Reads the curated schema loaded by make openlibrary-load. Run it with:
--   docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
--     < src/literary_data_platform/transform/sql/queries/most_read_authors.sql
--
-- Choices, each one a question an interviewer can ask:
-- - A reading is a row of the log on the shelf 'Already Read'. The source does not say who
--   the reader is: these are readings, not readers. One person who marks 200 novels of an
--   author counts 200 times.
-- - The log is reduced to one row for each work BEFORE the join with the authors. No other
--   table of events or editions is joined: joining two of them on work_id would pair every
--   row of the first with every row of the second, and multiply the counts.
-- - A work with two authors counts for both of them, so the readings of all the authors add
--   up to more than the readings of all the works.
-- - Without the suspected bulk import (D53): from May to September 2026 about 420,000 works
--   were marked as read with no edition, almost all with a rating of 4 on the same day.
-- - Works without an author (3% of the subset) are left out by the join.
WITH readings AS (
    SELECT
        work_id,
        count(*) AS readings
    FROM curated.reading_log
    WHERE shelf = 'Already Read'
      AND NOT (edition_id IS NULL AND date >= '2026-05-01' AND date < '2026-10-01')
    GROUP BY work_id
)
SELECT
    a.name,
    a.birth_year,
    sum(r.readings) AS readings,
    count(*) AS works_read
FROM readings AS r
JOIN curated.work_authors AS wa
    ON wa.work_id = r.work_id
JOIN curated.authors AS a
    ON a.author_id = wa.author_id
GROUP BY a.author_id
ORDER BY readings DESC, a.name
LIMIT 10;
