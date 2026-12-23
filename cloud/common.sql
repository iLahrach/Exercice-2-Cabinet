CREATE TABLE IF NOT EXISTS events(id text PRIMARY KEY,state text NOT NULL,reply text);
CREATE TABLE IF NOT EXISTS outbox(
 seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 token uuid UNIQUE NOT NULL, event text UNIQUE NOT NULL,
 channel text NOT NULL, body jsonb, created timestamptz NOT NULL DEFAULT now(),
 published timestamptz, attempts integer NOT NULL DEFAULT 0, finished timestamptz
);
CREATE INDEX IF NOT EXISTS outstanding ON outbox(channel,seq) WHERE finished IS NULL;
