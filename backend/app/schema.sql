create table if not exists model_versions (
  version integer primary key,
  max_train_item_id bigint not null,
  train_size integer not null,
  metrics jsonb not null,
  is_active boolean not null default false,
  notes text,
  created_at timestamptz not null default now()
);
create unique index if not exists model_versions_one_active on model_versions (is_active) where is_active;

create table if not exists scans (
  id bigint generated always as identity primary key,
  url text not null,
  host text not null,
  title text,
  client_id text not null,
  model_version integer not null references model_versions (version),
  candidate_count integer not null,
  created_at timestamptz not null default now()
);
create index if not exists scans_host_created on scans (host, created_at desc);

create table if not exists detections (
  id bigint generated always as identity primary key,
  scan_id bigint not null references scans (id) on delete cascade,
  ref text not null,
  category text not null,
  text text not null,
  confidence real not null,
  reasons jsonb not null,
  source text not null check (source in ('rules', 'learned')),
  created_at timestamptz not null default now()
);
create index if not exists detections_scan on detections (scan_id);

create table if not exists feedback (
  id bigint generated always as identity primary key,
  kind text not null check (kind in ('correct', 'incorrect', 'wrong_category', 'missed')),
  detection_id bigint references detections (id) on delete set null,
  scan_id bigint references scans (id) on delete set null,
  detected_category text,
  suggested_category text,
  text text not null,
  normalized text not null,
  url text not null,
  host text not null,
  client_id text not null,
  comment text,
  model_version integer,
  status text not null default 'pending' check (status in ('pending', 'approved', 'rejected')),
  final_label text,
  reviewer_note text,
  reviewed_at timestamptz,
  created_at timestamptz not null default now()
);
create unique index if not exists feedback_once_per_client
  on feedback (client_id, kind, normalized, coalesce(detection_id, 0));
create index if not exists feedback_status_created on feedback (status, created_at desc);

create table if not exists dataset_items (
  id bigint generated always as identity primary key,
  text text not null,
  normalized text not null,
  label text not null,
  split text not null check (split in ('train', 'test')),
  source text not null check (source in ('seed', 'feedback')),
  feedback_id bigint references feedback (id) on delete set null,
  created_at timestamptz not null default now()
);
create unique index if not exists dataset_items_unique on dataset_items (split, normalized, label);
