# CATONIX Online server (the ttt2-online Worker)

- `src/t6.js`: Tekken 6 (CATONIX), copied unchanged from the live Worker (2026-12-22).
- `src/wiiu.js`, `src/index.js`: Tekken Tag Tournament 2 (Wii U) rooms and match relay in the `Hub` Durable Object;
  the Xbox 360 version's online (`/ws`, `/info`) answers that it has ended.
- Tests: `node test/wiiu.test.mjs`.
- Deploy: GitHub Actions, workflow "CATONIX Online server", Run workflow with deploy = `deploy`. Needs the repository
  secret `CLOUDFLARE_API_TOKEN` (Cloudflare token template "Edit Cloudflare Workers"). Cloudflare keeps earlier
  versions: Workers & Pages > ttt2-online > Deployments can roll back.
