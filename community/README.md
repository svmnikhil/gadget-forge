# GadgetForge community site

The public website where makers list gadgets they designed with GadgetForge and then built. One Cloudflare
Worker serves the pages and the API; listings live in D1, photos and videos in R2. Design notes are in
`docs/community-and-package.md`.

## What it does

- **Projects** (`/`): every listed project as a card, its media first (the video, then build photos), with search.
- **A project** (`/p/<id>-<slug>`): the media, what was proven (checks, built, meter readings), the idea in the maker's
  words, the parts list with shop links, the checks, the design files to download, a star and a report button.
  Rendered on the server, with schema.org HowTo data and a sitemap, so search engines and AI assistants can read it.
- **A maker** (`/m/<login>`): their listed projects; signed in, also what each draft still needs.
- **Get GadgetForge** (`/get`): what it is, what you need and how to install the plugin.
- **Sign in** with GitHub. A signed-in maker makes a key at `/key` and pastes it into GadgetForge (Account, Community).
  Share in the app then publishes here.

A project is shown only when it meets the five rules the app shows: every check passed, built, one video of
10 seconds or less, three photos, every meter reading. The site counts the media itself; the checks, "built"
and the readings are as the maker's GadgetForge reported them, and the page says so.

## Run it on your computer

```sh
cd community
npm install
printf 'SESSION_SECRET="local-only"\nDEV_LOGIN="1"\nRELEASE_TOKEN="local-release-token"\n' > .dev.vars   # DEV_LOGIN: any name, no GitHub
npm run dev                                                         # http://127.0.0.1:8787
npm test
```

`test/flow.py` walks a whole maker session against the running site: sign in, make a key, publish, try a
14 second video, add photos, and check the pages, search, sitemap, range requests and stars.
`test/releases.py` publishes releases the way the GitHub workflow does and checks the rules: the release token,
never replacing a version, damaged uploads, withdrawing, the latest line the launcher reads, and the download page.

## Put it on Cloudflare (once)

1. `gadgetforge.app` is bought. If it was bought outside Cloudflare, add it to Cloudflare (Add a domain) and point the registrar's nameservers at the two Cloudflare gives you. `.app` sites only work over HTTPS;
   Cloudflare handles the certificate.
2. `npx wrangler login`
3. `npx wrangler d1 create gadgetforge-community` and put the printed `database_id` in `wrangler.jsonc`.
4. `npx wrangler r2 bucket create gadgetforge-media`
5. In `wrangler.jsonc`, uncomment the `routes` line for `gadgetforge.app`, and set `ADMIN_LOGIN` to your GitHub
   login (as admin, reporting a project with the word `hide` takes it down).
6. On GitHub, Settings, Developer settings, OAuth Apps, New: homepage `https://gadgetforge.app`, callback
   `https://gadgetforge.app/auth/callback`.
7. Secrets on the site: `npx wrangler secret put` for `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `SESSION_SECRET`
   and `RELEASE_TOKEN` (the last two: long random strings, e.g. `openssl rand -hex 32`).
8. In the GitHub repository, Settings, Secrets and variables, Actions:
   - variable `GF_SITE` = `https://gadgetforge.app`
   - secret `GF_RELEASE_TOKEN` = the same value as the site's `RELEASE_TOKEN`
   - secrets `CLOUDFLARE_API_TOKEN` (a token from the "Edit Cloudflare Workers" template, with D1 edit added) and
     `CLOUDFLARE_ACCOUNT_ID`
9. Push to `main`. From then on every push deploys the site and publishes a release (`.github/workflows/release.yml`).

Never set `DEV_LOGIN` on the deployed site: it lets anyone sign in as anyone.

## Releases of the plugin

Every push to `main` runs `.github/workflows/release.yml`: it deploys this site, runs the tests, builds the code at
that commit into `gadgetforge-<version>.tar.gz` (`scripts/build_release.py`), uploads it here and checks the
download, and keeps a second copy as a GitHub release. Versions are `<year>.<month>.<day>.<build>`.

- The site keeps every release in R2 under `rel/` and lists them all on `/get`. A version is never replaced: the
  same upload again is accepted (a re-run), different bytes under the same version are refused.
- The site computes each release's SHA-256 from the bytes it stored. The plugin's launcher reads
  `/api/releases/latest.txt` and checks every download against it.
- To pull back a bad release:
  `curl -X POST https://gadgetforge.app/api/releases/<version>/withdraw -H "authorization: Bearer $GF_RELEASE_TOKEN" -d '{}'`.
  It stays listed and downloadable but is never offered as the latest; send `{"withdrawn": false}` to undo.

## Limits, as built

- No rate limiting yet; add a Cloudflare rate limiting rule on `/api/` and `/signin` before announcing it.
- A photo up to 15 MB, a video up to 50 MB and 10 seconds, a design zip up to 20 MB. HEIC photos are refused
  (most browsers cannot show them); phones can share as JPEG.
- The remix line on a project page stays hidden (`REMIX_READY`) until the plugin can remix from an address.
