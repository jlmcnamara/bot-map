CREATE TABLE messages (id INTEGER PRIMARY KEY, agent_id TEXT NOT NULL, entry_id TEXT NOT NULL, role TEXT NOT NULL, timestamp_ms INTEGER NOT NULL, body TEXT NOT NULL);
INSERT INTO messages (agent_id, entry_id, role, timestamp_ms, body) VALUES
 ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa','1','user',1799999990000,'SECRET-BODY-TEXT https://x.example/p?q=1 me@example.org /home/box/secret'),
 ('aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa','2','assistant',1799999995000,'SECRET-BODY-TEXT reply'),
 ('bbbbbbbb-1111-4111-811b-bbbbbbbbbbbb','3','assistant',1799990000000,'SECRET-BODY-TEXT old'),
 ('cccccccc-3333-4333-8333-cccccccccccc','4','user',1700000000000,'SECRET-BODY-TEXT ancient'),
 ('99999999-9999-4999-8999-999999999999','5','user',1799999999000,'SECRET-BODY-TEXT unknown agent');
