-- Enforce one statement per farmer and canonical payment period.
-- Existing duplicate rows are never removed; the ALTER fails if any exist.
SELECT
    farmer_id,
    period_start,
    period_end,
    COUNT(*) AS duplicate_count
FROM payment_statements
GROUP BY farmer_id, period_start, period_end
HAVING COUNT(*) > 1;

SET @statement_period_unique_exists = (
    SELECT COUNT(*)
    FROM (
        SELECT
            index_name,
            GROUP_CONCAT(column_name ORDER BY seq_in_index) AS indexed_columns,
            MIN(non_unique) AS non_unique
        FROM information_schema.statistics
        WHERE table_schema = DATABASE()
          AND table_name = 'payment_statements'
        GROUP BY index_name
    ) AS statement_indexes
    WHERE indexed_columns = 'farmer_id,period_start,period_end'
      AND non_unique = 0
);

SET @statement_period_migration_sql = IF(
    @statement_period_unique_exists = 0,
    'ALTER TABLE payment_statements ADD UNIQUE KEY uq_payment_statements_farmer_period (farmer_id, period_start, period_end)',
    'SELECT ''Unique farmer-period statement key already exists'' AS migration_status'
);

PREPARE statement_period_migration FROM @statement_period_migration_sql;
EXECUTE statement_period_migration;
DEALLOCATE PREPARE statement_period_migration;
