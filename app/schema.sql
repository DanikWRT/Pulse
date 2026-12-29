pragma foreign_keys=on;
create table if not exists sources(
 id text primary key, text text not null, photo text, created text not null,
 received text not null, mode text not null, model text);
create table if not exists events(
 id text primary key, source text not null references sources(id),
 body text not null check(json_valid(body)), edited text);
create index if not exists source_idx on events(source);
