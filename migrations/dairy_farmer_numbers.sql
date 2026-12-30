-- Add a farmer-facing number that is unique within each dairy.
SET @dairy_farmer_number_exists = (
    SELECT COUNT(*)
    FROM information_schema.columns
    WHERE table_schema = DATABASE()
      AND table_name = 'farmers'
      AND column_name = 'dairy_farmer_no'
);

SET @dairy_farmer_number_add_sql = IF(
    @dairy_farmer_number_exists = 0,
    'ALTER TABLE farmers ADD COLUMN dairy_farmer_no INT NULL AFTER farmer_id',
    'SELECT ''dairy_farmer_no already exists'' AS migration_status'
);

PREPARE dairy_farmer_number_add FROM @dairy_farmer_number_add_sql;
EXECUTE dairy_farmer_number_add;
DEALLOCATE PREPARE dairy_farmer_number_add;

-- Existing farmers receive stable per-dairy numbers in farmer_id order.
UPDATE farmers f
JOIN (
    SELECT
        farmer_id,
        ROW_NUMBER() OVER (
            PARTITION BY dairy_id
            ORDER BY farmer_id
        ) AS dairy_number
    FROM farmers
) numbered ON numbered.farmer_id = f.farmer_id
SET f.dairy_farmer_no = numbered.dairy_number
WHERE f.dairy_farmer_no IS NULL;

ALTER TABLE farmers
    MODIFY COLUMN dairy_farmer_no INT NOT NULL;

SELECT dairy_id, dairy_farmer_no, COUNT(*) AS duplicate_count
FROM farmers
GROUP BY dairy_id, dairy_farmer_no
HAVING COUNT(*) > 1;

SET @dairy_farmer_number_key_exists = (
    SELECT COUNT(*)
    FROM (
        SELECT
            index_name,
            GROUP_CONCAT(column_name ORDER BY seq_in_index) AS indexed_columns,
            MIN(non_unique) AS non_unique
        FROM information_schema.statistics
        WHERE table_schema = DATABASE()
          AND table_name = 'farmers'
        GROUP BY index_name
    ) AS farmer_indexes
    WHERE indexed_columns = 'dairy_id,dairy_farmer_no'
      AND non_unique = 0
);

SET @dairy_farmer_number_key_sql = IF(
    @dairy_farmer_number_key_exists = 0,
    'ALTER TABLE farmers ADD UNIQUE KEY uq_farmer_dairy_number (dairy_id, dairy_farmer_no)',
    'SELECT ''Per-dairy farmer number key already exists'' AS migration_status'
);

PREPARE dairy_farmer_number_key FROM @dairy_farmer_number_key_sql;
EXECUTE dairy_farmer_number_key;
DEALLOCATE PREPARE dairy_farmer_number_key;
