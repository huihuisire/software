ALTER TABLE uploads ADD COLUMN base_revision INTEGER;
UPDATE uploads SET base_revision=(SELECT r.revision FROM requests r WHERE r.id=uploads.request_id)
 WHERE state='open' AND task_id IS NULL;
