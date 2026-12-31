CREATE TABLE topic_choices (
 service TEXT NOT NULL REFERENCES packages(id),
 topic TEXT NOT NULL,
 fingerprint TEXT NOT NULL,
 chosen BIGINT NOT NULL,
 PRIMARY KEY(service,topic,fingerprint)
);
CREATE INDEX topic_choice_window ON topic_choices(chosen);
ALTER TABLE packages ADD COLUMN auto_topics INTEGER NOT NULL DEFAULT 1;
ALTER TABLE materials ADD COLUMN topic TEXT;
ALTER TABLE materials ADD COLUMN interest_count INTEGER;
UPDATE materials SET topic='prepare' WHERE template='demo-copy-1' AND replace(title,'，办理前需要准备什么？','')<>title;
UPDATE materials SET topic='scope' WHERE template='demo-copy-1' AND replace(title,'，最终会拿到什么？','')<>title;
UPDATE materials SET topic='process' WHERE template='demo-copy-1' AND replace(title,'，购买后如何办理？','')<>title;
CREATE INDEX material_topics ON materials(service,topic,expires);
