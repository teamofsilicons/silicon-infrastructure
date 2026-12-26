-- Made-up data that looks like the odd corners of real data.
create extension if not exists citext;
create schema "Odd Schema";
create table people (id bigserial primary key, name text, email citext, note text, joined timestamptz, score double precision, balance numeric(20,6), tags text[], extra jsonb, raw bytea);
insert into people (name, email, note, joined, score, balance, tags, extra, raw)
select case when i % 7 = 0 then null when i % 7 = 1 then '' else 'Person ' || i end, 'User' || i || '@Example.test', repeat('long text 🙂 ', i % 40), timestamptz '1969-12-31 23:59:59.123456+05:30' + i * interval '1 hour 1 microsecond',
  i / 3.0, i * 1.000001, case when i % 5 = 0 then '{}' else array['a','b "quoted"', null, i::text] end, jsonb_build_object('n', i, 'emoji', '👩‍💻', 'empty', null), decode(md5(i::text), 'hex') from generate_series(1, 20000) i;
create table no_key (a text, b int); insert into no_key values ('same', 1), ('same', 1), ('same', 1), (null, null), ('tab	and
new line', 2);
create table "Odd Schema"."Table with ""quotes"" 100%" ("Column %s" text, "select" int); insert into "Odd Schema"."Table with ""quotes"" 100%" values ('x', 1), ('', 2);
create table events (at timestamptz not null, what text) partition by range (at);
create table events_old partition of events for values from (minvalue) to ('2026-01-01'); create table events_new partition of events for values from ('2026-01-01') to (maxvalue);
insert into events select timestamptz '2025-12-30' + i * interval '1 hour', 'e' || i from generate_series(1, 100) i;
create table orders (id bigint generated always as identity primary key, person bigint references people, cents int check (cents >= 0), twice int generated always as (cents * 2) stored);
-- BETWEEN gives a group inside a group. A restore writes the first two with fewer brackets, which means the same. The third one must stay as it is.
alter table orders add constraint sane check (cents between 0 and 1000000000 and person > 0 and coalesce('x) AND (y', '') <> ''), add constraint odd check (cents not between -9 and -5 or person > 0 or id > 0),
  add constraint grouped check ((cents > -1 and person > 0) or id > 0);
create index some_orders on orders (id) where cents between 5 and 50 and person > 0; create view good_orders as select id from orders where cents between 5 and 50 and person > 0 and id > 0;
insert into orders (person, cents) select i, i * 3 from generate_series(1, 500) i;
create table secrets_by_owner (id int primary key, owner text, body text); insert into secrets_by_owner values (1, 'a', 'x'), (2, 'b', 'y');
alter table secrets_by_owner enable row level security; alter table secrets_by_owner force row level security;
create policy own on secrets_by_owner to app_api using (owner = current_setting('app.owner', true));
grant select on secrets_by_owner to app_api;
create index people_joined on people (joined);
create function touch() returns trigger language plpgsql as $$ begin return new; end $$; create trigger t before update on orders for each row execute function touch();
create table nothing_yet (id serial primary key);
create table files (id int primary key, body bytea); -- one of 4 MB, one of 64 MB like the voice recordings in Write, one empty, one missing
insert into files values (1, decode(repeat(md5('1'), 250000), 'hex')), (2, decode(repeat(md5('2'), 4194304), 'hex')), (3, ''), (4, null);
create type mood as enum ('sad', 'ok', 'happy'); alter table nothing_yet add mood mood default 'ok';
create view everyone as select id, name from people;
grant usage on schema public to app_worker; grant select, delete on orders to app_worker; grant update (cents) on orders to app_api; grant usage on sequence people_id_seq to app_api;
alter default privileges in schema public grant select on tables to app_api;
grant select on people to app_migrator; -- the owner in the new database, who needs no such right there
create table feed (n xid8 default pg_current_xact_id(), what text); insert into feed (what) values ('x');
-- Together longer than 63 letters: Postgres 18 then makes up a shortened name for the rule NOT NULL.
create table organization_membership_invitations_waiting (invited_by_organization_member_id bigint not null, "Odd Name" text not null);
insert into organization_membership_invitations_waiting values (1, 'x');
