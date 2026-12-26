-- Ratings of the works by decade of first publication, from 1800 (step 2.10).
--
-- Reads the curated schema loaded by make openlibrary-load. Run it with:
--   docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
--     < src/literary_data_platform/transform/sql/queries/ratings_by_decade.sql
--
-- Choices, each one a question an interviewer can ask:
-- - first_year / 10 * 10 is the decade: dividing two integers drops the remainder, so 1813
--   becomes 181 and then 1810.
-- - The average is over the ratings, not over the works: a work with 500 ratings weighs 500
--   times one with a single rating. The average of the averages of the works would give both
--   the same weight.
-- - Without the suspected bulk import (D53): about 420,000 ratings from May to September
--   2026, all of 4 stars and with no edition.
-- - From 1800 only. Before, the works are few and many years are wrong: the first year of a
--   work is the one of its worst-dated edition ("Interview With the Vampire" is of 1672).
--   Works without a year are left out by the same condition.
-- - The decade of 1900 also holds works whose real year is unknown: 1900 is partly a
--   placeholder of the source.
SELECT
    w.first_year / 10 * 10 AS decade,
    count(DISTINCT r.work_id) AS rated_works,
    count(*) AS ratings,
    round(avg(r.rating), 2) AS average_rating
FROM curated.ratings AS r
JOIN curated.works AS w
    ON w.work_id = r.work_id
WHERE w.first_year >= 1800
  AND NOT (
      r.rating = 4
      AND r.edition_id IS NULL
      AND r.date >= '2026-05-01'
      AND r.date < '2026-10-01'
  )
GROUP BY decade
ORDER BY decade;
