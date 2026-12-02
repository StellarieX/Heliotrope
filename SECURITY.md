# Security

Supabase Auth provides identity. PostgreSQL row-level security isolates profiles and jobs by owner. The public profile directory exposes the username, display name, and photo. Execution and account endpoints verify bearer tokens and scope schedule access to the owner in application SQL. The current `heliotrope_api` policy grants the backend role access across execution schedule rows. The load-pool service reads active schedules and exposes aggregate results. Apply and test the SQL migration before exposing the application.

The coordinator page requires sign-in. Its public replay API accepts fixed scenario controls and has no access to individual account schedules through that route.

Keep the Supabase secret key and database URL on the backend only. The publishable key is intended for the browser and does not replace row-level security. Limit Supabase email confirmation redirect URLs and backend CORS origins to trusted deployments. Avoid logging access tokens or personal data.

Report security issues privately to the maintainers. Do not include credentials or personal data in public issues; rotate exposed credentials promptly.
