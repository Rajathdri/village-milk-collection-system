CREATE DATABASE village_milk_system;

USE village_milk_system;
CREATE TABLE users (
    user_id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(50) CHARACTER SET utf8mb4
        COLLATE utf8mb4_0900_as_cs NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    role ENUM('operator', 'farmer', 'administrator') NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE farmer_password_resets (
    user_id INT PRIMARY KEY,
    otp_hash CHAR(64) NOT NULL,
    expires_at DATETIME NOT NULL,
    attempts TINYINT UNSIGNED NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE
);

CREATE TABLE farmers (
    farmer_id INT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NULL,
    dairy_farmer_no INT NOT NULL,
    name VARCHAR(100) NOT NULL,
    village VARCHAR(100) NOT NULL,
    address VARCHAR(255) NULL,
    phone VARCHAR(15) NOT NULL,
    email VARCHAR(150) NULL,
    dairy_id INT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    UNIQUE KEY uq_farmers_user_id (user_id),
    FOREIGN KEY (user_id)
        REFERENCES users(user_id)
);
CREATE TABLE milk_rates (
    rate_id INT AUTO_INCREMENT PRIMARY KEY,
    rate_per_fat DECIMAL(8,2) NOT NULL DEFAULT 8.00,
    effective_from DATE NOT NULL,
    changed_by INT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (changed_by)
        REFERENCES users(user_id),

    CHECK (rate_per_fat > 0),
    UNIQUE (effective_from)
);
INSERT INTO milk_rates
(rate_per_fat, effective_from)
VALUES (8.00, '2026-01-01');
CREATE TABLE deliveries (
    delivery_id INT AUTO_INCREMENT PRIMARY KEY,
    farmer_id INT NOT NULL,
    delivery_date DATE NOT NULL,
    shift ENUM('morning', 'evening') NOT NULL,

    litres DECIMAL(8,2) NOT NULL,
    fat DECIMAL(4,2) NOT NULL,

    rate_per_fat DECIMAL(8,2) NOT NULL,
    rate_per_litre DECIMAL(8,2) NOT NULL,
    amount DECIMAL(10,2) NOT NULL,

    status ENUM('Accepted', 'Rejected') NOT NULL,

    recorded_by INT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (farmer_id)
        REFERENCES farmers(farmer_id),

    FOREIGN KEY (recorded_by)
        REFERENCES users(user_id),

    UNIQUE (farmer_id, delivery_date, shift),

    CHECK (litres > 0),
    CHECK (fat >= 0 AND fat <= 9),
    CHECK (rate_per_fat > 0),
    CHECK (amount >= 0)
);
CREATE TABLE delivery_cancellations (
    cancellation_id INT AUTO_INCREMENT PRIMARY KEY,
    delivery_id INT NOT NULL UNIQUE,
    reason VARCHAR(255) NOT NULL,
    cancelled_by INT NOT NULL,
    cancelled_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (delivery_id)
        REFERENCES deliveries(delivery_id),

    FOREIGN KEY (cancelled_by)
        REFERENCES users(user_id)
);
CREATE TABLE advances (
    advance_id INT AUTO_INCREMENT PRIMARY KEY,
    farmer_id INT NOT NULL,
    advance_date DATE NOT NULL,
    amount DECIMAL(10,2) NOT NULL,
    recorded_by INT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (farmer_id)
        REFERENCES farmers(farmer_id),

    FOREIGN KEY (recorded_by)
        REFERENCES users(user_id),

    CHECK (amount > 0)
);
CREATE TABLE payment_statements (
    statement_id INT AUTO_INCREMENT PRIMARY KEY,
    farmer_id INT NOT NULL,

    period_start DATE NOT NULL,
    period_end DATE NOT NULL,

    total_litres DECIMAL(10,2) NOT NULL DEFAULT 0,
    total_amount DECIMAL(12,2) NOT NULL DEFAULT 0,
    advance_total DECIMAL(12,2) NOT NULL DEFAULT 0,
    net_payable DECIMAL(12,2) NOT NULL DEFAULT 0,

    status ENUM('Draft', 'Finalized', 'Paid')
        DEFAULT 'Draft',

    generated_by INT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    finalized_at DATETIME NULL,
    finalized_by INT NULL,

    FOREIGN KEY (farmer_id)
        REFERENCES farmers(farmer_id),

    FOREIGN KEY (generated_by)
        REFERENCES users(user_id),

    FOREIGN KEY (finalized_by)
        REFERENCES users(user_id),

    UNIQUE (farmer_id, period_start, period_end),

    CHECK (period_end >= period_start),
    CHECK (total_litres >= 0),
    CHECK (total_amount >= 0),
    CHECK (advance_total >= 0),
    CHECK (net_payable >= 0)
);
CREATE TABLE statement_advances (
    statement_id INT NOT NULL,
    advance_id INT NOT NULL,
    deducted_amount DECIMAL(12,2) NOT NULL,

    PRIMARY KEY (statement_id, advance_id),
    INDEX idx_statement_advances_advance_id (advance_id),

    FOREIGN KEY (statement_id)
        REFERENCES payment_statements(statement_id),

    FOREIGN KEY (advance_id)
        REFERENCES advances(advance_id)
);
CREATE TABLE payments (
    payment_id INT AUTO_INCREMENT PRIMARY KEY,
    statement_id INT NOT NULL,

    amount_paid DECIMAL(12,2) NOT NULL,
    payment_date DATE NOT NULL,

    payment_method VARCHAR(50) DEFAULT 'Cash',

    recorded_by INT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (statement_id)
        REFERENCES payment_statements(statement_id),

    FOREIGN KEY (recorded_by)
        REFERENCES users(user_id),

    CHECK (amount_paid >= 0)
);
SHOW TABLES;
SELECT*FROM users;
DESC users

CREATE TABLE farmer_notifications (
    notification_id INT AUTO_INCREMENT PRIMARY KEY,
    farmer_id INT NOT NULL,
    delivery_id INT NULL,
    message TEXT NOT NULL,
    notification_type VARCHAR(50) NOT NULL DEFAULT 'delivery',
    related_record_id VARCHAR(100) NULL,
    email_sent_at DATETIME NULL,
    is_read TINYINT(1) DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (farmer_id) REFERENCES farmers(farmer_id),
    FOREIGN KEY (delivery_id) REFERENCES deliveries(delivery_id)
);

USE village_milk_system;

-- 1. Create dairies table
CREATE TABLE dairies (
    dairy_id INT NOT NULL AUTO_INCREMENT,
    dairy_code VARCHAR(30) NOT NULL,
    dairy_name VARCHAR(150) NOT NULL,
    address VARCHAR(255) NOT NULL,
    created_by_user_id INT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (dairy_id),
    UNIQUE KEY unique_dairy_code (dairy_code),
    UNIQUE KEY unique_dairy_name ((LOWER(TRIM(dairy_name)))),

    CONSTRAINT fk_dairy_secretary
        FOREIGN KEY (created_by_user_id)
        REFERENCES users(user_id)
);

CREATE TABLE advance_eligibility_settings (
    settings_id TINYINT NOT NULL PRIMARY KEY,
    lookback_days INT NOT NULL DEFAULT 30,
    minimum_delivery_days INT NOT NULL DEFAULT 10,
    minimum_percentage DECIMAL(5,2) NOT NULL DEFAULT 50.00,
    minimum_days_multiplier INT NOT NULL DEFAULT 15,
    maximum_percentage DECIMAL(5,2) NOT NULL DEFAULT 50.00,
    updated_by INT NULL,
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (updated_by) REFERENCES users(user_id)
);

CREATE TABLE advance_applications (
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
    FOREIGN KEY (farmer_id) REFERENCES farmers(farmer_id),
    FOREIGN KEY (dairy_id) REFERENCES dairies(dairy_id),
    FOREIGN KEY (reviewed_by) REFERENCES users(user_id)
);

CREATE TABLE advance_application_payments (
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
    FOREIGN KEY (application_id)
        REFERENCES advance_applications(application_id),
    FOREIGN KEY (advance_id) REFERENCES advances(advance_id),
    FOREIGN KEY (recorded_by) REFERENCES users(user_id)
);

CREATE TABLE payment_period_closures (
    dairy_id INT NOT NULL,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    closed_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    closed_by INT NOT NULL,
    PRIMARY KEY (dairy_id, period_start, period_end),
    FOREIGN KEY (dairy_id) REFERENCES dairies(dairy_id),
    FOREIGN KEY (closed_by) REFERENCES users(user_id),
    CHECK (period_end >= period_start)
);

-- 2. Create operators table
CREATE TABLE operators (
    user_id INT NOT NULL,
    dairy_id INT NOT NULL,
    operator_name VARCHAR(100) NOT NULL,
    email VARCHAR(150),
    phone VARCHAR(15) NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

    PRIMARY KEY (user_id),
    UNIQUE KEY unique_operator_dairy (dairy_id),

    CONSTRAINT fk_operator_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id),

    CONSTRAINT fk_operator_dairy
        FOREIGN KEY (dairy_id)
        REFERENCES dairies(dairy_id)
);

CREATE TABLE operator_payment_transfers (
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

    FOREIGN KEY (dairy_id) REFERENCES dairies(dairy_id),
    FOREIGN KEY (operator_user_id) REFERENCES users(user_id),
    FOREIGN KEY (recorded_by) REFERENCES users(user_id),
    CHECK (total_amount > 0)
);
CREATE TABLE operator_payment_transfer_allocations (
    transfer_id INT NOT NULL,
    statement_id INT NOT NULL,
    amount_allocated DECIMAL(12,2) NOT NULL,
    distributed_at DATETIME NULL,
    distributed_by INT NULL,
    distribution_method VARCHAR(50) NULL,

    PRIMARY KEY (transfer_id, statement_id),
    INDEX idx_operator_transfer_allocation_statement (statement_id),
    FOREIGN KEY (transfer_id)
        REFERENCES operator_payment_transfers(transfer_id),
    FOREIGN KEY (statement_id)
        REFERENCES payment_statements(statement_id),
    FOREIGN KEY (distributed_by) REFERENCES users(user_id),
    CHECK (amount_allocated > 0)
);

-- Add the farmer-number uniqueness and dairy relationship after dairies exists.
ALTER TABLE farmers
ADD INDEX idx_farmer_dairy (dairy_id),
ADD UNIQUE KEY uq_farmer_dairy_number (dairy_id, dairy_farmer_no),
ADD CONSTRAINT fk_farmer_dairy
    FOREIGN KEY (dairy_id)
    REFERENCES dairies(dairy_id);

ALTER TABLE operators
MODIFY phone VARCHAR(16) NOT NULL;
CREATE TABLE login_email_otps (
    user_id INT PRIMARY KEY,
    otp_hash VARCHAR(64) NOT NULL,
    expires_at DATETIME NOT NULL,
    attempts INT DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE
);
USE village_milk_system;

CREATE TABLE operator_password_otps (
    user_id INT PRIMARY KEY,
    otp_hash VARCHAR(64) NOT NULL,
    expires_at DATETIME NOT NULL,
    attempts INT DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE
);

USE village_milk_system;

CREATE TABLE farmer_password_resets (
    user_id INT PRIMARY KEY,
    otp_hash VARCHAR(64) NOT NULL,
    expires_at DATETIME NOT NULL,
    attempts INT DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,

    FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE
);

USE village_milk_system;

CREATE TABLE IF NOT EXISTS farmer_password_resets (
    user_id INT NOT NULL PRIMARY KEY,
    otp_hash VARCHAR(64) NOT NULL,
    expires_at DATETIME NOT NULL,
    attempts INT NOT NULL DEFAULT 0,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT fk_farmer_password_reset_user
        FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON DELETE CASCADE
);

SHOW TABLES LIKE 'farmer_password_resets';
USE village_milk_system;

SELECT username, COUNT(*) AS total
FROM users
GROUP BY username
HAVING COUNT(*) > 1;
ALTER TABLE users
ADD CONSTRAINT unique_login_username UNIQUE (username);
USE village_milk_system;

SELECT username, COUNT(*) AS total
FROM users
GROUP BY username
HAVING COUNT(*) > 1;
SHOW INDEX FROM users
WHERE Key_name = 'unique_login_username';