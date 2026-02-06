-- DB init placeholder
CREATE TABLE IF NOT EXISTS migrations (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TIMESTAMP WITHOUT TIME ZONE DEFAULT now()
);
