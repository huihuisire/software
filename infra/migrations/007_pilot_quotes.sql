CREATE TABLE pilot_quotes (
 request_id TEXT PRIMARY KEY REFERENCES requests(id),
 lead_id TEXT NOT NULL UNIQUE REFERENCES leads(id)
);
