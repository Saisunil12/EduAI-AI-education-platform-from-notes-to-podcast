-- Run once in your Supabase project's SQL Editor.
-- Notes and uploaded files are accessible only to their owner.
begin;

create table if not exists public.notes (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  title text not null,
  description text,
  file_path text not null,
  file_type text not null,
  file_size bigint,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.notes enable row level security;
grant select, insert, update, delete on public.notes to authenticated;
grant all on public.notes to service_role;

drop policy if exists notes_owner_access on public.notes;
create policy notes_owner_access on public.notes
  for all to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

insert into storage.buckets (id, name, public)
values ('pdf_files', 'pdf_files', false)
on conflict (id) do nothing;

drop policy if exists pdf_files_owner_access on storage.objects;
create policy pdf_files_owner_access on storage.objects
  for all to authenticated
  using (
    bucket_id = 'pdf_files'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  )
  with check (
    bucket_id = 'pdf_files'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  );

commit;
