-- Run once on an existing database. Existing statements and deliveries are preserved.

ALTER TABLE payment_statements
    ADD COLUMN finalized_at DATETIME NULL AFTER created_at,
    ADD COLUMN finalized_by INT NULL AFTER finalized_at,
    ADD KEY idx_payment_statements_finalized_by (finalized_by),
    ADD CONSTRAINT fk_payment_statements_finalized_by
        FOREIGN KEY (finalized_by) REFERENCES users(user_id);

CREATE TABLE IF NOT EXISTS payment_period_closures (
    dairy_id INT NOT NULL,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    closed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    closed_by INT NOT NULL,
    PRIMARY KEY (dairy_id, period_start, period_end),
    CONSTRAINT fk_payment_period_closure_dairy
        FOREIGN KEY (dairy_id) REFERENCES dairies(dairy_id),
    CONSTRAINT fk_payment_period_closure_user
        FOREIGN KEY (closed_by) REFERENCES users(user_id),
    CHECK (period_end >= period_start)
);
