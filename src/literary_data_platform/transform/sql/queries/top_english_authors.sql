-- The 10 authors with the most English texts on Project Gutenberg (step 1.6).
--
-- Reads the staging schema loaded by make gutenberg-load. Run it with:
--   docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
--     < src/literary_data_platform/transform/sql/queries/top_english_authors.sql
--
-- Choices, each one a question an interviewer can ask:
-- - Only entries of type 'Text': the catalogue also lists audio books, datasets, images.
-- - Only the role 'Author': illustrators, translators and editors are not authors.
-- - Without the placeholders 'Various', 'Anonymous' and 'Unknown': they are not people,
--   and on the 2026-12-08 data Various (3,653 books) and Anonymous (784) came first.
--   Listed by hand here; the curated layer (phase 3) should flag them once.
-- - English through EXISTS, not a JOIN on book_languages: a book in English and French
--   would otherwise appear twice and be counted twice.
-- - count(DISTINCT ebook_id): an author written twice in one book's list still counts
--   the book once.
-- - A book with two authors counts once for each of them.
-- - GROUP BY the primary key only: PostgreSQL knows that name and years depend on it
--   (functional dependency), so they can be selected without being grouped.
-- - The name breaks ties, so the order is the same on every run.
SELECT
    a.name,
    a.birth_year,
    a.death_year,
    count(DISTINCT b.ebook_id) AS english_books
FROM staging.gutenberg_books AS b
JOIN staging.gutenberg_book_authors AS ba
    ON ba.ebook_id = b.ebook_id
JOIN staging.gutenberg_authors AS a
    ON a.author_key = ba.author_key
WHERE b.type = 'Text'
  AND ba.role = 'Author'
  AND a.author_key NOT IN ('Various', 'Anonymous', 'Unknown')
  AND EXISTS (
      SELECT 1
      FROM staging.gutenberg_book_languages AS l
      WHERE l.ebook_id = b.ebook_id
        AND l.language = 'en'
  )
GROUP BY a.author_key
ORDER BY english_books DESC, a.name
LIMIT 10;
