-- Gabe's admin login. Change the email if he signs in with another address.
insert into public.admins (email) values ('founder@calsteadstudios.com') on conflict do nothing;
