-- Apply once after advance_applications_and_carryover.sql.
-- Existing per-dairy settings are retained; the lowest dairy_id's configured
-- values become the shared rule, or the existing defaults are used if none exist.

CREATE TABLE IF NOT EXISTS advance_eligibility_settings (
    settings_id TINYINT NOT NULL PRIMARY KEY,
    lookback_days INT NOT NULL DEFAULT 30,
    minimum_delivery_days INT NOT NULL DEFAULT 10,
    minimum_percentage DECIMAL(5,2) NOT NULL DEFAULT 50.00,
    minimum_days_multiplier INT NOT NULL DEFAULT 15,
    maximum_percentage DECIMAL(5,2) NOT NULL DEFAULT 50.00,
    updated_by INT NULL,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_advance_eligibility_settings_user
        FOREIGN KEY (updated_by) REFERENCES users(user_id)
);

INSERT IGNORE INTO advance_eligibility_settings (
    settings_id, lookback_days, minimum_delivery_days,
    minimum_percentage, minimum_days_multiplier,
    maximum_percentage, updated_by
)
SELECT
    1, lookback_days, minimum_delivery_days,
    minimum_percentage, minimum_days_multiplier,
    maximum_percentage, updated_by
FROM dairy_advance_settings
ORDER BY dairy_id
LIMIT 1;

INSERT IGNORE INTO advance_eligibility_settings (
    settings_id, lookback_days, minimum_delivery_days,
    minimum_percentage, minimum_days_multiplier,
    maximum_percentage
)
VALUES (1, 30, 10, 50.00, 15, 50.00);
