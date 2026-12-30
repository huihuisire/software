CREATE TABLE lead_conversions (
 order_id TEXT PRIMARY KEY REFERENCES orders(id),
 lead_id TEXT NOT NULL REFERENCES leads(id),
 linked_at BIGINT NOT NULL
);
CREATE INDEX lead_orders ON lead_conversions(lead_id);
CREATE INDEX recent_leads ON leads(visitor,service,created);
