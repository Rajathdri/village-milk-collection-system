CREATE TABLE IF NOT EXISTS audit_logs (
    audit_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NULL,
    user_role VARCHAR(30) NULL,
    action VARCHAR(100) NOT NULL,
    related_record_id VARCHAR(100) NULL,
    change_info TEXT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_audit_created_at (created_at),
    INDEX idx_audit_user_id (user_id),
    INDEX idx_audit_action (action)
);

CREATE TABLE IF NOT EXISTS complaints (
    complaint_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    farmer_id INT NOT NULL,
    dairy_id INT NOT NULL,
    category VARCHAR(50) NOT NULL,
    subject VARCHAR(150) NOT NULL,
    description TEXT NOT NULL,
    status ENUM('Open','In Progress','Resolved','Closed')
        NOT NULL DEFAULT 'Open',
    assigned_operator_id INT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_complaint_farmer (farmer_id),
    INDEX idx_complaint_dairy (dairy_id),
    INDEX idx_complaint_status (status),
    FOREIGN KEY (farmer_id) REFERENCES farmers(farmer_id),
    FOREIGN KEY (dairy_id) REFERENCES dairies(dairy_id),
    FOREIGN KEY (assigned_operator_id) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS complaint_responses (
    response_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    complaint_id BIGINT NOT NULL,
    responder_user_id INT NOT NULL,
    responder_role VARCHAR(30) NOT NULL,
    response TEXT NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_response_complaint (complaint_id),
    FOREIGN KEY (complaint_id) REFERENCES complaints(complaint_id)
        ON DELETE CASCADE,
    FOREIGN KEY (responder_user_id) REFERENCES users(user_id)
);

ALTER TABLE deliveries
    ADD COLUMN IF NOT EXISTS snf DECIMAL(4,2) NULL;

ALTER TABLE milk_rates
    ADD COLUMN IF NOT EXISTS snf_rate_per_snf DECIMAL(8,2) NOT NULL DEFAULT 0.00,
    ADD COLUMN IF NOT EXISTS pricing_mode ENUM('fat','snf','combined')
        NOT NULL DEFAULT 'fat';

ALTER TABLE farmer_notifications
    MODIFY delivery_id INT NULL,
    ADD COLUMN IF NOT EXISTS notification_type VARCHAR(50) NOT NULL DEFAULT 'delivery',
    ADD COLUMN IF NOT EXISTS related_record_id VARCHAR(100) NULL,
    ADD COLUMN IF NOT EXISTS email_sent_at DATETIME NULL;
