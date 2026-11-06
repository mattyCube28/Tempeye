-- TempEye PostgreSQL 16 Database Schema (3NF, 14 tables)

CREATE TABLE equipment_passports (
	id UUID NOT NULL, 
	serial_number VARCHAR(100) NOT NULL, 
	qr_token VARCHAR(128) NOT NULL, 
	name_uk VARCHAR(200) NOT NULL, 
	name_en VARCHAR(200) NOT NULL, 
	model_code VARCHAR(100) NOT NULL, 
	location_name VARCHAR(255) NOT NULL, 
	latitude FLOAT, 
	longitude FLOAT, 
	commissioned_at TIMESTAMP WITH TIME ZONE, 
	inspection_interval_days INTEGER NOT NULL, 
	temp_min_c FLOAT NOT NULL, 
	temp_max_c FLOAT NOT NULL, 
	humidity_max_pct FLOAT NOT NULL, 
	status VARCHAR(24) NOT NULL, 
	last_heartbeat_at TIMESTAMP WITH TIME ZONE, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_equipment_passports_serial_number ON equipment_passports (serial_number);

CREATE UNIQUE INDEX ix_equipment_passports_qr_token ON equipment_passports (qr_token);

CREATE TABLE users (
	id UUID NOT NULL, 
	email VARCHAR(255) NOT NULL, 
	password_hash VARCHAR(255) NOT NULL, 
	full_name VARCHAR(150) NOT NULL, 
	role VARCHAR(32) NOT NULL, 
	preferred_language VARCHAR(8) NOT NULL, 
	preferred_unit_system VARCHAR(16) NOT NULL, 
	timezone VARCHAR(64) NOT NULL, 
	gdpr_consent_at TIMESTAMP WITH TIME ZONE, 
	is_active BOOLEAN NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_users_email ON users (email);

CREATE TABLE audit_logs (
	id BIGSERIAL NOT NULL, 
	actor_user_id UUID, 
	action VARCHAR(100) NOT NULL, 
	entity_type VARCHAR(64) NOT NULL, 
	entity_id VARCHAR(64) NOT NULL, 
	old_values_json JSONB, 
	new_values_json JSONB, 
	ip_address VARCHAR(45), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(actor_user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_audit_logs_action ON audit_logs (action);

CREATE INDEX ix_audit_logs_entity_type ON audit_logs (entity_type);

CREATE INDEX ix_audit_logs_actor_user_id ON audit_logs (actor_user_id);

CREATE INDEX ix_audit_logs_created_at ON audit_logs (created_at);

CREATE TABLE certificates (
	id UUID NOT NULL, 
	equipment_id UUID, 
	subject_name VARCHAR(150) NOT NULL, 
	serial_number VARCHAR(100) NOT NULL, 
	fingerprint_sha256 VARCHAR(64) NOT NULL, 
	public_key_pem TEXT, 
	api_key_hash VARCHAR(64) NOT NULL, 
	status VARCHAR(24) NOT NULL, 
	issued_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	revoked_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(equipment_id) REFERENCES equipment_passports (id) ON DELETE SET NULL, 
	UNIQUE (serial_number), 
	UNIQUE (fingerprint_sha256)
);

CREATE UNIQUE INDEX ix_certificates_api_key_hash ON certificates (api_key_hash);

CREATE INDEX ix_certificates_equipment_id ON certificates (equipment_id);

CREATE TABLE checklist_templates (
	id UUID NOT NULL, 
	code VARCHAR(64) NOT NULL, 
	title_uk VARCHAR(200) NOT NULL, 
	title_en VARCHAR(200) NOT NULL, 
	version INTEGER NOT NULL, 
	is_active BOOLEAN NOT NULL, 
	created_by UUID, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(created_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX ix_checklist_templates_code ON checklist_templates (code);

CREATE TABLE equipment_documents (
	id UUID NOT NULL, 
	equipment_id UUID NOT NULL, 
	title_uk VARCHAR(200) NOT NULL, 
	title_en VARCHAR(200) NOT NULL, 
	doc_type VARCHAR(32) NOT NULL, 
	file_url VARCHAR(500) NOT NULL, 
	checksum_sha256 VARCHAR(64) NOT NULL, 
	file_size_bytes INTEGER NOT NULL, 
	is_verified BOOLEAN NOT NULL, 
	uploaded_by UUID, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(equipment_id) REFERENCES equipment_passports (id) ON DELETE CASCADE, 
	FOREIGN KEY(uploaded_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_equipment_documents_equipment_id ON equipment_documents (equipment_id);

CREATE TABLE telemetry_aggregates (
	id UUID NOT NULL, 
	equipment_id UUID NOT NULL, 
	bucket_start TIMESTAMP WITH TIME ZONE NOT NULL, 
	granularity VARCHAR(16) NOT NULL, 
	avg_temp_c FLOAT NOT NULL, 
	min_temp_c FLOAT NOT NULL, 
	max_temp_c FLOAT NOT NULL, 
	avg_humidity_pct FLOAT NOT NULL, 
	breach_count INTEGER NOT NULL, 
	sample_count INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_telemetry_aggregate_bucket UNIQUE (equipment_id, granularity, bucket_start), 
	FOREIGN KEY(equipment_id) REFERENCES equipment_passports (id) ON DELETE CASCADE
);

CREATE INDEX ix_telemetry_aggregates_equipment_id ON telemetry_aggregates (equipment_id);

CREATE TABLE telemetry_records (
	id BIGSERIAL NOT NULL, 
	equipment_id UUID NOT NULL, 
	recorded_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	received_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	temperature_c FLOAT NOT NULL, 
	humidity_pct FLOAT NOT NULL, 
	enclosure_open BOOLEAN NOT NULL, 
	rssi_dbm INTEGER, 
	source_mode VARCHAR(32) NOT NULL, 
	client_record_id UUID, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_telemetry_idempotency UNIQUE (equipment_id, client_record_id), 
	FOREIGN KEY(equipment_id) REFERENCES equipment_passports (id) ON DELETE CASCADE
);

CREATE INDEX ix_telemetry_equipment_recorded ON telemetry_records (equipment_id, recorded_at);

CREATE TABLE checklist_items (
	id UUID NOT NULL, 
	template_id UUID NOT NULL, 
	order_index INTEGER NOT NULL, 
	question_uk VARCHAR(400) NOT NULL, 
	question_en VARCHAR(400) NOT NULL, 
	field_type VARCHAR(24) NOT NULL, 
	options_json JSONB, 
	is_required BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(template_id) REFERENCES checklist_templates (id) ON DELETE CASCADE
);

CREATE INDEX ix_checklist_items_template_id ON checklist_items (template_id);

CREATE TABLE inspection_tasks (
	id UUID NOT NULL, 
	equipment_id UUID NOT NULL, 
	template_id UUID NOT NULL, 
	assigned_to UUID, 
	scheduled_due_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	status VARCHAR(24) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(equipment_id) REFERENCES equipment_passports (id) ON DELETE CASCADE, 
	FOREIGN KEY(template_id) REFERENCES checklist_templates (id) ON DELETE RESTRICT, 
	FOREIGN KEY(assigned_to) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_inspection_tasks_assigned_to ON inspection_tasks (assigned_to);

CREATE INDEX ix_inspection_tasks_equipment_id ON inspection_tasks (equipment_id);

CREATE TABLE inspections (
	id UUID NOT NULL, 
	task_id UUID, 
	equipment_id UUID NOT NULL, 
	template_id UUID NOT NULL, 
	engineer_id UUID NOT NULL, 
	client_uuid UUID NOT NULL, 
	started_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	completed_at TIMESTAMP WITH TIME ZONE, 
	synced_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	gps_lat FLOAT, 
	gps_lng FLOAT, 
	answers_json JSONB NOT NULL, 
	status VARCHAR(24) NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (task_id), 
	FOREIGN KEY(task_id) REFERENCES inspection_tasks (id) ON DELETE SET NULL, 
	FOREIGN KEY(equipment_id) REFERENCES equipment_passports (id) ON DELETE RESTRICT, 
	FOREIGN KEY(template_id) REFERENCES checklist_templates (id) ON DELETE RESTRICT, 
	FOREIGN KEY(engineer_id) REFERENCES users (id) ON DELETE RESTRICT
);

CREATE UNIQUE INDEX ix_inspections_client_uuid ON inspections (client_uuid);

CREATE INDEX ix_inspections_equipment_id ON inspections (equipment_id);

CREATE INDEX ix_inspections_engineer_id ON inspections (engineer_id);

CREATE TABLE defects (
	id UUID NOT NULL, 
	equipment_id UUID NOT NULL, 
	inspection_id UUID, 
	reported_by UUID, 
	title VARCHAR(200) NOT NULL, 
	description TEXT NOT NULL, 
	severity VARCHAR(24) NOT NULL, 
	status VARCHAR(24) NOT NULL, 
	detected_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	resolved_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(equipment_id) REFERENCES equipment_passports (id) ON DELETE CASCADE, 
	FOREIGN KEY(inspection_id) REFERENCES inspections (id) ON DELETE SET NULL, 
	FOREIGN KEY(reported_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_defects_inspection_id ON defects (inspection_id);

CREATE INDEX ix_defects_equipment_id ON defects (equipment_id);

CREATE TABLE service_acts (
	id UUID NOT NULL, 
	inspection_id UUID NOT NULL, 
	act_number VARCHAR(64) NOT NULL, 
	llm_provider VARCHAR(64), 
	llm_model VARCHAR(128), 
	draft_text TEXT NOT NULL, 
	final_text TEXT, 
	status VARCHAR(24) NOT NULL, 
	signed_by UUID, 
	signed_at TIMESTAMP WITH TIME ZONE, 
	signature_hash VARCHAR(128), 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (inspection_id), 
	FOREIGN KEY(inspection_id) REFERENCES inspections (id) ON DELETE RESTRICT, 
	FOREIGN KEY(signed_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE UNIQUE INDEX ix_service_acts_act_number ON service_acts (act_number);

CREATE TABLE defect_photos (
	id UUID NOT NULL, 
	defect_id UUID NOT NULL, 
	file_url VARCHAR(500) NOT NULL, 
	checksum_sha256 VARCHAR(64) NOT NULL, 
	captured_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(defect_id) REFERENCES defects (id) ON DELETE CASCADE
);

CREATE INDEX ix_defect_photos_defect_id ON defect_photos (defect_id);
