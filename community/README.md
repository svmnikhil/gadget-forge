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
printf 'SESSION_SECRET="local-only"\nDEV_LOGIN="1"\n' > .dev.vars   # DEV_LOGIN: sign in with any name, no GitHub
npm run dev                                                         # http://127.0.0.1:8787
npm test
```

`test/flow.py` walks a whole maker session against the running site: sign in, make a key, publish, try a
14 second video, add photos, and check the pages, search, sitemap, range requests and stars.

## Put it on Cloudflare

1. `npx wrangler login`
2. `npx wrangler d1 create gadgetforge-community` and put the printed `database_id` in `wrangler.jsonc`.
3. `npx wrangler r2 bucket create gadgetforge-media`
4. On GitHub, Settings, Developer settings, OAuth Apps, New: homepage `https://<your domain>`, callback
   `https://<your domain>/auth/callback`.
5. Secrets: `npx wrangler secret put GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, and `SESSION_SECRET` (any long random
   string).
6. In `wrangler.jsonc`, set `ADMIN_LOGIN` to your GitHub login. As admin, reporting a project with the word `hide`
   takes it down.
7. `npm run deploy`, then add your domain to the Worker in the Cloudflare dashboard.

Never set `DEV_LOGIN` on the deployed site: it lets anyone sign in as anyone.

## Limits, as built

- No rate limiting yet; add a Cloudflare rate limiting rule on `/api/` and `/signin` before announcing it.
- A photo up to 15 MB, a video up to 50 MB and 10 seconds, a design zip up to 20 MB. HEIC photos are refused
  (most browsers cannot show them); phones can share as JPEG.
- The remix line on a project page stays hidden (`REMIX_READY`) until the plugin can remix from an address.
