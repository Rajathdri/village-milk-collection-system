-- Run once on an existing database. Existing advances and statements are preserved.

ALTER TABLE farmer_notifications
    MODIFY delivery_id INT NULL,
    ADD COLUMN IF NOT EXISTS notification_type VARCHAR(50)
        NOT NULL DEFAULT 'delivery',
    ADD COLUMN IF NOT EXISTS related_record_id VARCHAR(100) NULL,
    ADD COLUMN IF NOT EXISTS email_sent_at DATETIME NULL;

ALTER TABLE statement_advances
    ADD COLUMN IF NOT EXISTS deducted_amount DECIMAL(12,2) NULL
        AFTER advance_id;

UPDATE statement_advances sa
JOIN advances a ON a.advance_id = sa.advance_id
SET sa.deducted_amount = a.amount
WHERE sa.deducted_amount IS NULL;

ALTER TABLE statement_advances
    ADD INDEX IF NOT EXISTS idx_statement_advances_advance_id (advance_id);

ALTER TABLE statement_advances
    MODIFY deducted_amount DECIMAL(12,2) NOT NULL,
    DROP INDEX advance_id;

CREATE TABLE IF NOT EXISTS dairy_advance_settings (
    dairy_id INT NOT NULL PRIMARY KEY,
    lookback_days INT NOT NULL DEFAULT 30,
    minimum_delivery_days INT NOT NULL DEFAULT 10,
    minimum_percentage DECIMAL(5,2) NOT NULL DEFAULT 50.00,
    minimum_days_multiplier INT NOT NULL DEFAULT 15,
    maximum_percentage DECIMAL(5,2) NOT NULL DEFAULT 50.00,
    updated_by INT NULL,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT fk_dairy_advance_settings_dairy
        FOREIGN KEY (dairy_id) REFERENCES dairies(dairy_id),
    CONSTRAINT fk_dairy_advance_settings_user
        FOREIGN KEY (updated_by) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS advance_applications (
    application_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    farmer_id INT NOT NULL,
    dairy_id INT NOT NULL,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    lookback_days INT NOT NULL,
    minimum_delivery_days INT NOT NULL,
    minimum_percentage DECIMAL(5,2) NOT NULL,
    minimum_days_multiplier INT NOT NULL,
    maximum_percentage DECIMAL(5,2) NOT NULL,
    eligible_delivery_days INT NOT NULL,
    total_earnings DECIMAL(12,2) NOT NULL,
    average_daily_earnings DECIMAL(12,2) NOT NULL,
    outstanding_balance DECIMAL(12,2) NOT NULL,
    minimum_amount DECIMAL(12,2) NOT NULL,
    maximum_amount DECIMAL(12,2) NOT NULL,
    requested_amount DECIMAL(12,2) NOT NULL,
    approved_amount DECIMAL(12,2) NULL,
    paid_amount DECIMAL(12,2) NOT NULL DEFAULT 0.00,
    status ENUM(
        'Pending', 'Approved', 'Denied', 'Cancelled',
        'Partially Paid', 'Paid'
    ) NOT NULL DEFAULT 'Pending',
    terms_accepted_at DATETIME NOT NULL,
    administrator_remarks TEXT NULL,
    reviewed_by INT NULL,
    reviewed_at DATETIME NULL,
    last_payment_date DATE NULL,
    last_payment_method VARCHAR(50) NULL,
    last_transaction_reference VARCHAR(100) NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    cancelled_at DATETIME NULL,
    INDEX idx_advance_applications_farmer (farmer_id, created_at),
    INDEX idx_advance_applications_dairy_status (dairy_id, status, created_at),
    CONSTRAINT fk_advance_applications_farmer
        FOREIGN KEY (farmer_id) REFERENCES farmers(farmer_id),
    CONSTRAINT fk_advance_applications_dairy
        FOREIGN KEY (dairy_id) REFERENCES dairies(dairy_id),
    CONSTRAINT fk_advance_applications_reviewer
        FOREIGN KEY (reviewed_by) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS advance_application_payments (
    payment_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    application_id BIGINT NOT NULL,
    advance_id INT NOT NULL,
    payment_amount DECIMAL(12,2) NOT NULL,
    payment_date DATE NOT NULL,
    payment_method VARCHAR(50) NOT NULL,
    reference_number VARCHAR(100) NULL,
    administrator_remarks TEXT NULL,
    recorded_by INT NOT NULL,
    submission_token CHAR(36) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_advance_application_payment_advance (advance_id),
    UNIQUE KEY uq_advance_application_payment_token (submission_token),
    INDEX idx_advance_application_payment_application
        (application_id, payment_date, payment_id),
    CONSTRAINT fk_advance_application_payment_application
        FOREIGN KEY (application_id)
        REFERENCES advance_applications(application_id),
    CONSTRAINT fk_advance_application_payment_advance
        FOREIGN KEY (advance_id) REFERENCES advances(advance_id),
    CONSTRAINT fk_advance_application_payment_user
        FOREIGN KEY (recorded_by) REFERENCES users(user_id)
);
