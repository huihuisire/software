ALTER TABLE requests ADD COLUMN redacted BIGINT;
CREATE INDEX retention_queue ON requests(state,redacted,closed,updated);
CREATE INDEX expires_blobs ON blobs(expires) WHERE deleted IS NULL;
CREATE INDEX expires_uploads ON uploads(expires);
CREATE INDEX request_inputs ON blobs(request_id,created);
