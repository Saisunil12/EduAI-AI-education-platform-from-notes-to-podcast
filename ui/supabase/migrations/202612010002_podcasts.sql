-- Run after 202612010001_notes_uploads.sql in the Supabase SQL Editor.
begin;

create table if not exists public.podcasts (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  note_id uuid references public.notes(id) on delete set null,
  title text not null,
  description text,
  file_path text not null,
  duration double precision,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.podcasts enable row level security;
grant select, insert, update, delete on public.podcasts to authenticated;
grant all on public.podcasts to service_role;

drop policy if exists podcasts_owner_access on public.podcasts;
create policy podcasts_owner_access on public.podcasts
  for all to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);

insert into storage.buckets (id, name, public)
values ('podcast_audio', 'podcast_audio', false)
on conflict (id) do nothing;

drop policy if exists podcast_audio_owner_access on storage.objects;
create policy podcast_audio_owner_access on storage.objects
  for all to authenticated
  using (
    bucket_id = 'podcast_audio'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  )
  with check (
    bucket_id = 'podcast_audio'
    and (storage.foldername(name))[1] = (select auth.uid())::text
  );

commit;
