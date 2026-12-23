-- Apply as the database owner after creating the login roles.
DO $$
DECLARE
 d text := current_database();
BEGIN
 IF d <> 'dispatch' THEN RAISE EXCEPTION 'Unexpected database'; END IF;
 EXECUTE format('REVOKE CONNECT ON DATABASE %I FROM PUBLIC', d);
 EXECUTE format('GRANT CONNECT ON DATABASE %I TO inbox_%s, publish_%s, work_%s', d,d,d,d);
 EXECUTE format('GRANT USAGE ON SCHEMA public TO inbox_%s, publish_%s, work_%s', d,d,d);
 EXECUTE format('GRANT INSERT ON outbox TO inbox_%s',d);
 EXECUTE format('GRANT SELECT(event) ON outbox TO inbox_%s',d);
 EXECUTE format('GRANT SELECT(seq,token,channel,attempts,finished,published,created),UPDATE(published,attempts) ON outbox TO publish_%s',d);
 EXECUTE format('GRANT SELECT,UPDATE(body,finished) ON outbox TO work_%s',d);
 EXECUTE format('GRANT SELECT,INSERT,UPDATE ON events TO work_%s',d);

   GRANT CONNECT ON DATABASE dispatch TO admin_dispatch;
   GRANT USAGE ON SCHEMA public TO admin_dispatch;
   GRANT SELECT ON persons,rx,permits TO work_dispatch;
   GRANT SELECT,INSERT,UPDATE ON deliveries,inbox,delivery_errors,clinic_log TO work_dispatch;
   GRANT SELECT,INSERT,UPDATE ON persons,rx,permits,deliveries,inbox,events,clinic_log TO admin_dispatch;
   GRANT SELECT ON delivery_errors TO admin_dispatch;
   GRANT INSERT,SELECT(event) ON outbox TO admin_dispatch;
   GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO admin_dispatch,work_dispatch;

END $$;
