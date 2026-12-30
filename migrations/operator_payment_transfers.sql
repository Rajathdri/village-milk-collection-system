-- Store secretary-to-operator transfers separately from payments received by farmers.
CREATE TABLE IF NOT EXISTS operator_payment_transfers (
    transfer_id INT AUTO_INCREMENT PRIMARY KEY,
    dairy_id INT NOT NULL,
    operator_user_id INT NOT NULL,
    total_amount DECIMAL(12,2) NOT NULL,
    payment_date DATE NOT NULL,
    payment_method VARCHAR(50) NOT NULL,
    status ENUM('Pending', 'Partially Distributed', 'Distributed')
        NOT NULL DEFAULT 'Pending',
    recorded_by INT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    KEY idx_operator_payment_transfers_dairy_date (dairy_id, payment_date),
    CONSTRAINT fk_operator_transfer_dairy
        FOREIGN KEY (dairy_id) REFERENCES dairies(dairy_id),
    CONSTRAINT fk_operator_transfer_operator
        FOREIGN KEY (operator_user_id) REFERENCES users(user_id),
    CONSTRAINT fk_operator_transfer_recorded_by
        FOREIGN KEY (recorded_by) REFERENCES users(user_id),
    CHECK (total_amount > 0)
);

CREATE TABLE IF NOT EXISTS operator_payment_transfer_allocations (
    transfer_id INT NOT NULL,
    statement_id INT NOT NULL,
    amount_allocated DECIMAL(12,2) NOT NULL,
    distributed_at DATETIME NULL,
    distributed_by INT NULL,
    distribution_method VARCHAR(50) NULL,
    PRIMARY KEY (transfer_id, statement_id),
    KEY idx_operator_transfer_allocation_statement (statement_id),
    CONSTRAINT fk_operator_transfer_allocation_transfer
        FOREIGN KEY (transfer_id)
        REFERENCES operator_payment_transfers(transfer_id),
    CONSTRAINT fk_operator_transfer_allocation_statement
        FOREIGN KEY (statement_id)
        REFERENCES payment_statements(statement_id),
    CONSTRAINT fk_operator_transfer_allocation_distributed_by
        FOREIGN KEY (distributed_by) REFERENCES users(user_id),
    CHECK (amount_allocated > 0)
);

-- Allow individual and operator-confirmed installments to create multiple
-- payment records for a statement, and support all available payment methods.
SET @payments_statement_nonunique_index = (
    SELECT index_name
    FROM information_schema.statistics
    WHERE table_schema = DATABASE()
      AND table_name = 'payments'
      AND column_name = 'statement_id'
      AND seq_in_index = 1
      AND non_unique = 1
    LIMIT 1
);

SET @payments_nonunique_migration_sql = IF(
    @payments_statement_nonunique_index IS NULL,
    'ALTER TABLE payments ADD INDEX idx_payments_statement_id (statement_id)',
    'SELECT ''A non-unique statement payment index already exists'' AS migration_status'
);

PREPARE payments_nonunique_migration FROM @payments_nonunique_migration_sql;
EXECUTE payments_nonunique_migration;
DEALLOCATE PREPARE payments_nonunique_migration;

SET @payments_statement_unique_index = (
    SELECT index_name
    FROM (
        SELECT
            index_name,
            GROUP_CONCAT(column_name ORDER BY seq_in_index) AS indexed_columns,
            MIN(non_unique) AS non_unique
        FROM information_schema.statistics
        WHERE table_schema = DATABASE()
          AND table_name = 'payments'
        GROUP BY index_name
    ) AS payment_indexes
    WHERE indexed_columns = 'statement_id'
      AND non_unique = 0
      AND index_name <> 'PRIMARY'
    LIMIT 1
);

SET @payments_unique_migration_sql = IF(
    @payments_statement_unique_index IS NULL,
    'SELECT ''No unique statement payment index to remove'' AS migration_status',
    CONCAT(
        'ALTER TABLE payments DROP INDEX `',
        REPLACE(@payments_statement_unique_index, '`', '``'),
        '`'
    )
);

PREPARE payments_unique_migration FROM @payments_unique_migration_sql;
EXECUTE payments_unique_migration;
DEALLOCATE PREPARE payments_unique_migration;

ALTER TABLE payments
    MODIFY payment_method VARCHAR(50) DEFAULT 'Cash';
