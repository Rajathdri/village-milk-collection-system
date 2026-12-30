USE village_milk_system;

SELECT
    LOWER(TRIM(dairy_name)) AS normalized_dairy_name,
    COUNT(*) AS duplicate_count
FROM dairies
GROUP BY LOWER(TRIM(dairy_name))
HAVING COUNT(*) > 1;

ALTER TABLE dairies
    ADD UNIQUE INDEX unique_dairy_name ((LOWER(TRIM(dairy_name))));
