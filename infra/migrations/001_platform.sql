CREATE TABLE settings (
 key TEXT PRIMARY KEY, value TEXT NOT NULL
);
CREATE TABLE accounts (
 id TEXT PRIMARY KEY, role TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
 factor TEXT, epoch INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE challenges (
 id TEXT PRIMARY KEY, account TEXT NOT NULL REFERENCES accounts(id),
 digest TEXT NOT NULL, expires BIGINT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE sessions (
 digest TEXT PRIMARY KEY, account TEXT NOT NULL REFERENCES accounts(id),
 epoch INTEGER NOT NULL, expires BIGINT NOT NULL, verified BIGINT NOT NULL
);
CREATE TABLE throttles (
 bucket TEXT PRIMARY KEY, count INTEGER NOT NULL, expires BIGINT NOT NULL
);
CREATE TABLE packages (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, sku TEXT UNIQUE NOT NULL,
 price INTEGER NOT NULL, valid_until BIGINT NOT NULL, mode TEXT NOT NULL,
 shop TEXT NOT NULL, allowlist TEXT NOT NULL, daily INTEGER NOT NULL,
 issue INTEGER NOT NULL, deliver INTEGER NOT NULL, dispatch INTEGER NOT NULL,
 template TEXT NOT NULL, workflow TEXT NOT NULL, rules TEXT NOT NULL,
 max_cost INTEGER NOT NULL, max_steps INTEGER NOT NULL, max_seconds INTEGER NOT NULL
);
CREATE TABLE orders (
 id TEXT PRIMARY KEY, shop TEXT NOT NULL, child TEXT NOT NULL,
 service TEXT NOT NULL REFERENCES packages(id), amount INTEGER NOT NULL,
 units INTEGER NOT NULL, paid BIGINT, refunded BIGINT, refund_amount INTEGER NOT NULL DEFAULT 0,
 buyer TEXT, attribution TEXT, test INTEGER NOT NULL, source TEXT NOT NULL,
 status TEXT NOT NULL, UNIQUE(shop, child)
);
CREATE TABLE trade_events (
 id TEXT PRIMARY KEY, shop TEXT NOT NULL, child TEXT NOT NULL, kind TEXT NOT NULL,
 fingerprint TEXT NOT NULL, at BIGINT NOT NULL, actor TEXT NOT NULL
);
CREATE INDEX trade_lookup ON trade_events(shop,child,kind);
CREATE TABLE rights (
 id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES orders(id),
 unit INTEGER NOT NULL, state TEXT NOT NULL, digest TEXT UNIQUE,
 expires BIGINT NOT NULL, owner TEXT REFERENCES accounts(id),
 policy TEXT NOT NULL, created BIGINT NOT NULL, UNIQUE(order_id,unit)
);
CREATE TABLE requests (
 id TEXT PRIMARY KEY, right_id TEXT UNIQUE NOT NULL REFERENCES rights(id),
 owner TEXT NOT NULL REFERENCES accounts(id), service TEXT NOT NULL REFERENCES packages(id),
 stage TEXT NOT NULL, state TEXT NOT NULL, fields TEXT NOT NULL,
 revision INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 0,
 submitted BIGINT, created BIGINT NOT NULL, updated BIGINT NOT NULL,
 due BIGINT NOT NULL, active_set TEXT, notice TEXT, authority INTEGER NOT NULL DEFAULT 1,
 handler TEXT, released BIGINT, closed BIGINT
);
CREATE INDEX requests_owner ON requests(owner,updated);
CREATE INDEX requests_queue ON requests(state,due);
CREATE TABLE inputs (
 request_id TEXT NOT NULL REFERENCES requests(id), version INTEGER NOT NULL,
 fields TEXT NOT NULL, manifest TEXT NOT NULL, policy TEXT NOT NULL,
 digest TEXT NOT NULL, at BIGINT NOT NULL, PRIMARY KEY(request_id,version)
);
CREATE TABLE progress (
 id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id),
 stage TEXT NOT NULL, at BIGINT NOT NULL, seq INTEGER NOT NULL, UNIQUE(request_id,seq)
);
CREATE TABLE tasks (
 id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id),
 kind TEXT NOT NULL, slot TEXT NOT NULL, label TEXT NOT NULL, content TEXT,
 state TEXT NOT NULL, due BIGINT NOT NULL, created BIGINT NOT NULL, done BIGINT,
 evidence TEXT, resume TEXT NOT NULL
);
CREATE UNIQUE INDEX one_pending ON tasks(request_id) WHERE state='pending';
CREATE TABLE uploads (
 id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id),
 task_id TEXT, slot TEXT NOT NULL, name TEXT NOT NULL, length INTEGER NOT NULL,
 digest TEXT NOT NULL, received INTEGER NOT NULL DEFAULT 0, expires BIGINT NOT NULL,
 state TEXT NOT NULL, blob_id TEXT
);
CREATE TABLE chunks (
 upload_id TEXT NOT NULL REFERENCES uploads(id), start_at INTEGER NOT NULL,
 data TEXT NOT NULL, PRIMARY KEY(upload_id,start_at)
);
CREATE TABLE blobs (
 id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id),
 area TEXT NOT NULL, slot TEXT NOT NULL, name TEXT NOT NULL,
 digest TEXT NOT NULL, size INTEGER NOT NULL, scan TEXT NOT NULL,
 expires BIGINT NOT NULL, created BIGINT NOT NULL, deleted BIGINT
);
CREATE INDEX blobs_request ON blobs(request_id,area,slot);
CREATE TABLE attachments (
 request_id TEXT NOT NULL REFERENCES requests(id),
 slot TEXT NOT NULL, blob_id TEXT NOT NULL REFERENCES blobs(id),
 PRIMARY KEY(request_id,slot)
);
CREATE TABLE events (
 id TEXT PRIMARY KEY, dedup TEXT UNIQUE NOT NULL, kind TEXT NOT NULL,
 ref TEXT NOT NULL, version INTEGER NOT NULL, channel TEXT NOT NULL,
 status TEXT NOT NULL, tries INTEGER NOT NULL DEFAULT 0,
 available BIGINT NOT NULL, created BIGINT NOT NULL, sent BIGINT, error TEXT
);
CREATE INDEX event_due ON events(status,available);
CREATE TABLE runs (
 id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id), version INTEGER NOT NULL,
 channel TEXT NOT NULL, generation INTEGER NOT NULL,
 state TEXT NOT NULL, token TEXT, lease BIGINT, attempts INTEGER NOT NULL DEFAULT 0,
 available BIGINT NOT NULL, created BIGINT NOT NULL, started BIGINT, finished BIGINT,
 error TEXT, cost INTEGER NOT NULL DEFAULT 0, steps INTEGER NOT NULL DEFAULT 0,
 versions TEXT NOT NULL, evidence TEXT, UNIQUE(request_id,version,channel,generation)
);
CREATE INDEX runs_due ON runs(state,available);
CREATE TABLE attempts (
 run_id TEXT NOT NULL REFERENCES runs(id), attempt INTEGER NOT NULL, started BIGINT NOT NULL,
 finished BIGINT, status TEXT NOT NULL, error TEXT, PRIMARY KEY(run_id,attempt)
);
CREATE TABLE results (
 id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id),
 set_id TEXT NOT NULL, run_id TEXT, blob_id TEXT REFERENCES blobs(id),
 name TEXT NOT NULL, link TEXT, channel TEXT NOT NULL, kind TEXT NOT NULL,
 status TEXT NOT NULL, created BIGINT NOT NULL, released BIGINT
);
CREATE INDEX results_request ON results(request_id,set_id);
CREATE TABLE downloads (
 id TEXT PRIMARY KEY, result_id TEXT NOT NULL REFERENCES results(id),
 request_id TEXT NOT NULL REFERENCES requests(id), account TEXT NOT NULL, at BIGINT NOT NULL
);
CREATE TABLE messages (
 id TEXT PRIMARY KEY, dedup TEXT UNIQUE NOT NULL, ref TEXT NOT NULL,
 kind TEXT NOT NULL, status TEXT NOT NULL, created BIGINT NOT NULL, receipt TEXT, error TEXT
);
CREATE TABLE tickets (
 id TEXT PRIMARY KEY, ref TEXT NOT NULL, kind TEXT NOT NULL, owner TEXT NOT NULL,
 state TEXT NOT NULL, created BIGINT NOT NULL, resolved BIGINT, resolution TEXT
);
CREATE UNIQUE INDEX open_ticket ON tickets(ref,kind) WHERE state='open';
CREATE TABLE audit (
 id TEXT PRIMARY KEY, ref TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
 reason TEXT NOT NULL, at BIGINT NOT NULL, trace TEXT
);
CREATE INDEX audit_lookup ON audit(ref,at);
