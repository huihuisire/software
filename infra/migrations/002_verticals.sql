CREATE TABLE rules (
 id TEXT PRIMARY KEY, agency TEXT NOT NULL, category TEXT NOT NULL, version TEXT NOT NULL,
 authorization TEXT NOT NULL, checklist TEXT NOT NULL, valid_from BIGINT NOT NULL,
 valid_until BIGINT NOT NULL, UNIQUE(agency,category,version)
);
CREATE TABLE case_events (
 id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id),
 channel TEXT NOT NULL, case_no TEXT NOT NULL, kind TEXT NOT NULL,
 evidence TEXT REFERENCES blobs(id), at BIGINT NOT NULL, recorded BIGINT NOT NULL,
 actor TEXT NOT NULL, source TEXT NOT NULL, fingerprint TEXT NOT NULL,
 status TEXT NOT NULL, comparison TEXT
);
CREATE INDEX case_lookup ON case_events(request_id,recorded);
CREATE TABLE case_numbers (
 channel TEXT NOT NULL, case_no TEXT NOT NULL, request_id TEXT UNIQUE NOT NULL REFERENCES requests(id),
 PRIMARY KEY(channel,case_no)
);
CREATE TABLE markets (
 request_id TEXT NOT NULL REFERENCES requests(id), channel TEXT NOT NULL,
 rule TEXT NOT NULL, state TEXT NOT NULL, generation INTEGER NOT NULL DEFAULT 0,
 receipt TEXT, link TEXT, PRIMARY KEY(request_id,channel)
);
CREATE TABLE facts (
 id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id), version INTEGER NOT NULL,
 key TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL, origin TEXT NOT NULL,
 purpose TEXT NOT NULL, valid INTEGER NOT NULL, UNIQUE(request_id,version,key)
);
CREATE TABLE citations (
 request_id TEXT NOT NULL REFERENCES requests(id), chapter TEXT NOT NULL,
 fact_id TEXT NOT NULL REFERENCES facts(id), valid INTEGER NOT NULL,
 PRIMARY KEY(request_id,chapter,fact_id)
);
CREATE TABLE costs (
 id TEXT PRIMARY KEY, right_id TEXT NOT NULL REFERENCES rights(id),
 kind TEXT NOT NULL, cents INTEGER NOT NULL, seconds INTEGER NOT NULL,
 actor TEXT NOT NULL, at BIGINT NOT NULL
);
CREATE TABLE funnel (
 id TEXT PRIMARY KEY, visitor TEXT NOT NULL, campaign TEXT NOT NULL,
 service TEXT NOT NULL, action TEXT NOT NULL, right_id TEXT, at BIGINT NOT NULL,
 UNIQUE(visitor,service,action)
);
CREATE TABLE consents (
 account TEXT NOT NULL, purpose TEXT NOT NULL, allowed INTEGER NOT NULL,
 changed BIGINT NOT NULL, PRIMARY KEY(account,purpose)
);
CREATE TABLE leads (
 id TEXT PRIMARY KEY, service TEXT NOT NULL, visitor TEXT, account TEXT,
 deadline TEXT NOT NULL, readiness TEXT NOT NULL, handoff INTEGER NOT NULL,
 created BIGINT NOT NULL, state TEXT NOT NULL, basis TEXT NOT NULL
);
CREATE TABLE materials (
 id TEXT PRIMARY KEY, service TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
 body TEXT NOT NULL, basis TEXT NOT NULL, template TEXT NOT NULL, status TEXT NOT NULL,
 expires BIGINT NOT NULL, created BIGINT NOT NULL, approved_by TEXT, approved BIGINT
);
CREATE TABLE channels (
 id TEXT PRIMARY KEY, enabled INTEGER NOT NULL, expires BIGINT NOT NULL,
 zone TEXT NOT NULL, permitted TEXT NOT NULL
);
CREATE TABLE publications (
 id TEXT PRIMARY KEY, material TEXT NOT NULL REFERENCES materials(id), channel TEXT NOT NULL,
 target TEXT NOT NULL, due BIGINT NOT NULL, state TEXT NOT NULL, sent BIGINT,
 receipt TEXT UNIQUE, error TEXT, confirmed BIGINT, UNIQUE(material,channel,target)
);
CREATE TABLE dispatches (
 right_id TEXT PRIMARY KEY REFERENCES rights(id), recipient TEXT NOT NULL, state TEXT NOT NULL,
 ciphertext TEXT, receipt TEXT UNIQUE, created BIGINT NOT NULL, updated BIGINT NOT NULL
);
