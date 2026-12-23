CREATE TABLE IF NOT EXISTS persons(
  pid TEXT PRIMARY KEY, phone TEXT UNIQUE NOT NULL, name TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS rx(
  id SERIAL PRIMARY KEY, pid TEXT NOT NULL REFERENCES persons(pid),
  version INTEGER NOT NULL, digest TEXT UNIQUE NOT NULL, pdf BYTEA NOT NULL,
  created TEXT DEFAULT to_char(current_timestamp, 'YYYY-MM-DD HH24:MI:SS'), UNIQUE(pid,version));
CREATE TABLE IF NOT EXISTS permits(
  id SERIAL PRIMARY KEY, pid TEXT NOT NULL REFERENCES persons(pid),
  rxid INTEGER NOT NULL REFERENCES rx(id), granted TEXT DEFAULT to_char(current_timestamp, 'YYYY-MM-DD HH24:MI:SS'), revoked TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS single_active ON permits(pid) WHERE revoked IS NULL;
CREATE TABLE IF NOT EXISTS inbox(
  id SERIAL PRIMARY KEY, event TEXT UNIQUE NOT NULL, pid TEXT, sender TEXT, line TEXT,
  digest TEXT, pdf BYTEA, decision TEXT NOT NULL, created TEXT DEFAULT to_char(current_timestamp, 'YYYY-MM-DD HH24:MI:SS'));
CREATE INDEX IF NOT EXISTS inbox_lookup ON inbox(pid,digest);
CREATE TABLE IF NOT EXISTS deliveries(
  id SERIAL PRIMARY KEY, event TEXT UNIQUE NOT NULL, pid TEXT NOT NULL,
  rxid INTEGER NOT NULL REFERENCES rx(id), permit INTEGER NOT NULL REFERENCES permits(id),
  report INTEGER REFERENCES inbox(id), kind TEXT NOT NULL, reason TEXT,
  line TEXT, recipient TEXT, meta TEXT UNIQUE, created TEXT DEFAULT to_char(current_timestamp, 'YYYY-MM-DD HH24:MI:SS'));
CREATE UNIQUE INDEX IF NOT EXISTS one_primary ON deliveries(permit) WHERE kind!='resend';
CREATE UNIQUE INDEX IF NOT EXISTS one_report ON deliveries(report) WHERE kind!='resend';
CREATE TABLE IF NOT EXISTS delivery_errors(
    event TEXT PRIMARY KEY REFERENCES deliveries(event) ON DELETE CASCADE,
    stage TEXT, http INTEGER, code BIGINT, subcode BIGINT, category TEXT);
CREATE TABLE IF NOT EXISTS clinic_log(
 seq BIGSERIAL PRIMARY KEY, stamp TEXT DEFAULT to_char(current_timestamp, 'YYYY-MM-DD HH24:MI:SS'),
 patient TEXT, action TEXT, event TEXT);
