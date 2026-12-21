CREATE DATABASE IF NOT EXISTS tuition_management CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE tuition_management;
CREATE TABLE users (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
 username VARCHAR(100) NOT NULL UNIQUE,
 password_hash VARCHAR(255) NOT NULL,
 role ENUM('admin','teacher','student') NOT NULL,
 is_active BOOLEAN NOT NULL DEFAULT TRUE,
 created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB;


CREATE TABLE notice_attachments (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
 title VARCHAR(255) NOT NULL,
 original_filename VARCHAR(255) NOT NULL,
 mime_type VARCHAR(100) NOT NULL,
 file_size BIGINT UNSIGNED NOT NULL,
 cloudinary_url VARCHAR(1000) NULL,
 cloudinary_public_id VARCHAR(500) NULL,
 cloudinary_resource_type VARCHAR(20) NULL,
 data MEDIUMBLOB NULL,
 uploaded_by BIGINT UNSIGNED NOT NULL,
 target_type ENUM('all','student','class') NOT NULL DEFAULT 'all',
 target_student_id BIGINT UNSIGNED NULL,
 target_class_id BIGINT UNSIGNED NULL,
 created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_notice_attachments_created(created_at),
 INDEX idx_notice_attachments_target_student(target_student_id),
 INDEX idx_notice_attachments_target_class(target_class_id),
 FOREIGN KEY(uploaded_by) REFERENCES users(id)
) ENGINE=InnoDB;

CREATE TABLE photo_assets (
 id VARCHAR(100) PRIMARY KEY,
 mime_type VARCHAR(50) NOT NULL,
 cloudinary_url VARCHAR(1000) NULL,
 cloudinary_public_id VARCHAR(500) NULL,
 cloudinary_resource_type VARCHAR(20) NULL,
 data MEDIUMBLOB NULL,
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

-- Revoked JWT IDs. New deployments use short-lived tokens plus server-side revocation on logout.
CREATE TABLE IF NOT EXISTS token_blocklist (
 jti VARCHAR(36) PRIMARY KEY,
 user_id BIGINT UNSIGNED NOT NULL,
 revoked_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 expires_at DATETIME NULL,
 INDEX idx_token_blocklist_user(user_id),
 FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- Single-use AI confirmation nonces shared across application workers.
CREATE TABLE IF NOT EXISTS ai_action_nonces (
 nonce VARCHAR(64) PRIMARY KEY,
 expires_at DATETIME NOT NULL,
 INDEX idx_ai_action_nonces_expires(expires_at)
) ENGINE=InnoDB;

CREATE TABLE admins (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, user_id BIGINT UNSIGNED NOT NULL UNIQUE,
 name VARCHAR(150) NOT NULL, email VARCHAR(255), phone VARCHAR(30),
 FOREIGN KEY(user_id) REFERENCES users(id)
) ENGINE=InnoDB;
CREATE TABLE teachers (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, user_id BIGINT UNSIGNED NOT NULL UNIQUE,
 teacher_id VARCHAR(30) NOT NULL UNIQUE, name VARCHAR(150) NOT NULL, photo VARCHAR(500),
 gender VARCHAR(30), dob DATE, phone VARCHAR(30), email VARCHAR(255), address TEXT, aadhaar_number VARCHAR(20),
 qualification VARCHAR(255), experience VARCHAR(100), joining_date DATE,
 status ENUM('active','inactive') NOT NULL DEFAULT 'active',
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 FOREIGN KEY(user_id) REFERENCES users(id)
) ENGINE=InnoDB;
CREATE TABLE parents (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, name VARCHAR(150) NOT NULL,
 relationship VARCHAR(80), phone VARCHAR(30), email VARCHAR(255), address TEXT
) ENGINE=InnoDB;
CREATE TABLE students (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, user_id BIGINT UNSIGNED NOT NULL UNIQUE,
 student_id VARCHAR(30) NOT NULL UNIQUE, name VARCHAR(150) NOT NULL, photo VARCHAR(500),
 gender VARCHAR(30), dob DATE, phone VARCHAR(30), address TEXT, school_name VARCHAR(255), aadhaar_number VARCHAR(20),
 admission_date DATE, status ENUM('active','inactive') NOT NULL DEFAULT 'active',
 parent_id BIGINT UNSIGNED, FOREIGN KEY(user_id) REFERENCES users(id),
 FOREIGN KEY(parent_id) REFERENCES parents(id) ON DELETE SET NULL
) ENGINE=InnoDB;
CREATE TABLE subjects (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, name VARCHAR(100) NOT NULL UNIQUE, is_active BOOLEAN NOT NULL DEFAULT TRUE
) ENGINE=InnoDB;
CREATE TABLE classes (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, class_name VARCHAR(100) NOT NULL, batch VARCHAR(100) NOT NULL,
 subject_id BIGINT UNSIGNED NOT NULL, room VARCHAR(100), max_students INT NOT NULL DEFAULT 30, course_type ENUM('paid','free') NOT NULL DEFAULT 'paid',
 status ENUM('active','inactive') NOT NULL DEFAULT 'active',
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 INDEX idx_classes_status(status),
 FOREIGN KEY(subject_id) REFERENCES subjects(id)
) ENGINE=InnoDB;
CREATE TABLE teacher_classes (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, teacher_id BIGINT UNSIGNED NOT NULL, class_id BIGINT UNSIGNED NOT NULL,
 day_of_week TINYINT UNSIGNED NOT NULL, start_time TIME NOT NULL, end_time TIME NOT NULL,
 status ENUM('active','inactive') NOT NULL DEFAULT 'active',
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 FOREIGN KEY(teacher_id) REFERENCES teachers(id), FOREIGN KEY(class_id) REFERENCES classes(id),
 INDEX idx_teacher_schedule(teacher_id,day_of_week,start_time,end_time)
) ENGINE=InnoDB;
CREATE TABLE IF NOT EXISTS schedule_exceptions (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
 class_id BIGINT UNSIGNED NOT NULL,
 allocation_id BIGINT UNSIGNED NULL,
 week_start DATE NOT NULL,
 schedule_date DATE NULL,
 target_date DATE NULL,
 kind ENUM('delete','reschedule','extra','weekly_time') NOT NULL,
 start_time TIME NULL,
 end_time TIME NULL,
 teacher_id BIGINT UNSIGNED NULL,
 created_by BIGINT UNSIGNED NOT NULL,
 created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_schedule_exceptions_class_week(class_id,week_start),
 INDEX idx_schedule_exceptions_date(class_id,schedule_date),
 FOREIGN KEY(class_id) REFERENCES classes(id) ON DELETE CASCADE,
 FOREIGN KEY(allocation_id) REFERENCES teacher_classes(id) ON DELETE CASCADE,
 FOREIGN KEY(teacher_id) REFERENCES teachers(id) ON DELETE SET NULL,
 FOREIGN KEY(created_by) REFERENCES users(id)
) ENGINE=InnoDB;

CREATE TABLE student_classes (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, student_id BIGINT UNSIGNED NOT NULL, class_id BIGINT UNSIGNED NOT NULL,
 assigned_at DATETIME DEFAULT CURRENT_TIMESTAMP, status ENUM('active','inactive') NOT NULL DEFAULT 'active',
 completed_at DATETIME NULL,
 completed_fee_periods JSON NULL,
 UNIQUE KEY uq_student_class(student_id,class_id),
 FOREIGN KEY(student_id) REFERENCES students(id), FOREIGN KEY(class_id) REFERENCES classes(id)
) ENGINE=InnoDB;
CREATE TABLE fee_structures (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, class_id BIGINT UNSIGNED NOT NULL, monthly_fee DECIMAL(10,2) NOT NULL,
 effective_from DATE NOT NULL, effective_to DATE NULL,
 status ENUM('active','inactive') NOT NULL DEFAULT 'active', created_by BIGINT UNSIGNED NULL,
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 FOREIGN KEY(class_id) REFERENCES classes(id), FOREIGN KEY(created_by) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB;
CREATE TABLE fee_payments (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, student_id BIGINT UNSIGNED NOT NULL, fee_month DATE NOT NULL,
 amount DECIMAL(10,2) NOT NULL, payment_date DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 payment_method ENUM('cash','upi','bank_transfer','other') NOT NULL, collected_by BIGINT UNSIGNED NOT NULL,
 receipt_number VARCHAR(50) NOT NULL UNIQUE, notes TEXT,
 INDEX idx_fee_payments_student_month_payment(student_id,fee_month,payment_date,id),
 INDEX idx_fee_payments_student_payment_date(student_id,payment_date,id),
 FOREIGN KEY(student_id) REFERENCES students(id), FOREIGN KEY(collected_by) REFERENCES users(id)
) ENGINE=InnoDB;
CREATE TABLE receipts (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, fee_payment_id BIGINT UNSIGNED NOT NULL UNIQUE,
 receipt_number VARCHAR(50) NOT NULL UNIQUE, generated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(fee_payment_id) REFERENCES fee_payments(id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE homework (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, class_id BIGINT UNSIGNED NOT NULL, teacher_id BIGINT UNSIGNED NOT NULL,
 subject_id BIGINT UNSIGNED NOT NULL, homework_date DATE NOT NULL, due_date DATE NOT NULL,
 title VARCHAR(255) NOT NULL, description TEXT NOT NULL,
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 FOREIGN KEY(class_id) REFERENCES classes(id), FOREIGN KEY(teacher_id) REFERENCES teachers(id), FOREIGN KEY(subject_id) REFERENCES subjects(id)
) ENGINE=InnoDB;
CREATE TABLE classwork (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, class_id BIGINT UNSIGNED NOT NULL, teacher_id BIGINT UNSIGNED NOT NULL,
 subject_id BIGINT UNSIGNED NOT NULL, work_date DATE NOT NULL, topic VARCHAR(255) NOT NULL,
 description TEXT NOT NULL, notes TEXT,
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 FOREIGN KEY(class_id) REFERENCES classes(id), FOREIGN KEY(teacher_id) REFERENCES teachers(id), FOREIGN KEY(subject_id) REFERENCES subjects(id)
) ENGINE=InnoDB;
CREATE TABLE classwork_attachments (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
 classwork_id BIGINT UNSIGNED NOT NULL,
 original_filename VARCHAR(255) NOT NULL,
 mime_type VARCHAR(255) NOT NULL DEFAULT 'application/octet-stream',
 file_size BIGINT UNSIGNED NOT NULL,
 cloudinary_url VARCHAR(1000) NULL,
 cloudinary_public_id VARCHAR(500) NULL,
 cloudinary_resource_type VARCHAR(20) NULL,
 data MEDIUMBLOB NULL,
 uploaded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 INDEX idx_classwork_attachments_work(classwork_id),
 FOREIGN KEY(classwork_id) REFERENCES classwork(id) ON DELETE CASCADE
) ENGINE=InnoDB;
CREATE TABLE audit_logs (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY, actor_user_id BIGINT UNSIGNED NULL, action VARCHAR(100) NOT NULL,
 entity_type VARCHAR(100) NOT NULL, entity_id BIGINT UNSIGNED NULL, description TEXT,
 created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(actor_user_id) REFERENCES users(id) ON DELETE SET NULL
) ENGINE=InnoDB;


-- Attendance: one record per student, course and calendar date.
CREATE TABLE IF NOT EXISTS attendance (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
 student_id BIGINT UNSIGNED NOT NULL,
 class_id BIGINT UNSIGNED NOT NULL,
 attendance_date DATE NOT NULL,
 session_start_time TIME NULL,
 session_end_time TIME NULL,
 status ENUM('present','absent') NOT NULL,
 marked_by BIGINT UNSIGNED NOT NULL,
 created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 UNIQUE KEY uq_attendance_student_class_session (student_id,class_id,attendance_date,session_start_time,session_end_time),
 CONSTRAINT fk_attendance_student FOREIGN KEY (student_id) REFERENCES students(id),
 CONSTRAINT fk_attendance_class FOREIGN KEY (class_id) REFERENCES classes(id),
 CONSTRAINT fk_attendance_marker FOREIGN KEY (marked_by) REFERENCES users(id)
);


CREATE TABLE IF NOT EXISTS enquiries (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
 name VARCHAR(150) NOT NULL,
 phone VARCHAR(30) NOT NULL,
 message TEXT NOT NULL,
 status ENUM('new','read','resolved') NOT NULL DEFAULT 'new',
 admin_note TEXT NULL,
 created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 INDEX idx_enquiries_status_created(status,created_at)
) ENGINE=InnoDB;


CREATE TABLE IF NOT EXISTS complaints (
 id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
 student_id BIGINT UNSIGNED NOT NULL,
 class_id BIGINT UNSIGNED NULL,
 complaint_date DATE NOT NULL,
 subject VARCHAR(255) NOT NULL,
 description TEXT NOT NULL,
 status ENUM('open','in_progress','resolved') NOT NULL DEFAULT 'open',
 admin_note TEXT NULL,
 created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
 updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
 FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE,
 FOREIGN KEY(class_id) REFERENCES classes(id) ON DELETE SET NULL,
 INDEX idx_complaints_student_date(student_id,complaint_date),
 INDEX idx_complaints_status(status),
 INDEX idx_complaints_class_id(class_id)
);

CREATE TABLE IF NOT EXISTS official_documents (
 registration_number VARCHAR(80) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
 document_type ENUM('result','registration_certificate','admit_card','certificate') NOT NULL,
 course_id BIGINT NOT NULL DEFAULT 0,
 course_name VARCHAR(255) NULL,
 mime_type VARCHAR(50) NOT NULL,
 payload MEDIUMBLOB NULL,
 storage_key VARCHAR(1000) NULL,
 original_filename VARCHAR(255) NULL,
 file_size INT NULL,
 uploaded_at DATETIME NULL,
 PRIMARY KEY(registration_number,document_type,course_id)
) ENGINE=InnoDB;

-- Performance indexes (included for fresh installations).
CREATE INDEX idx_teacher_classes_teacher_status ON teacher_classes(teacher_id,status);
CREATE INDEX idx_teacher_classes_class_status ON teacher_classes(class_id,status);
CREATE INDEX idx_schedule_exceptions_class_week ON schedule_exceptions(class_id,week_start);
CREATE INDEX idx_schedule_exceptions_class_target ON schedule_exceptions(class_id,target_date,kind);
CREATE INDEX idx_student_classes_class_status ON student_classes(class_id,status);
CREATE INDEX idx_student_classes_student_status ON student_classes(student_id,status);
CREATE INDEX idx_fee_payments_student_month_date ON fee_payments(student_id,fee_month,payment_date);
CREATE INDEX idx_fee_payments_month ON fee_payments(fee_month);
CREATE INDEX idx_attendance_class_date_session ON attendance(class_id,attendance_date,session_start_time,session_end_time);
