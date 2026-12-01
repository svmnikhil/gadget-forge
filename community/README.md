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

## Put it on Cloudflare

Nobody signs in to wrangler: the release workflow sets the site up and deploys it on every push to `main`, with
`scripts/cloudflare-setup.sh`. The first run creates the D1 database and the R2 bucket; every run applies database
changes, deploys, and copies the site's secrets from the GitHub repository's secrets.

Repository secrets (Settings, Secrets and variables, Actions):
- `CLOUDFLARE_API_TOKEN` (the "Edit Cloudflare Workers" template, with Account, D1, Edit added) and
  `CLOUDFLARE_ACCOUNT_ID`
- `GF_RELEASE_TOKEN`: a long random string (`openssl rand -hex 32`); the build publishes releases with it
- `GF_GITHUB_CLIENT_ID` and `GF_GITHUB_CLIENT_SECRET`: from a GitHub OAuth app (Settings, Developer settings,
  OAuth Apps) with homepage `https://gadgetforge.app` and callback `https://gadgetforge.app/auth/callback`.
  Without them the site works, but "Sign in with GitHub" is off.
- `GF_SESSION_SECRET` (optional): otherwise one is derived from `GF_RELEASE_TOKEN`.

The address: the site goes on `gadgetforge.app` by itself once the domain is active in the same Cloudflare
account (bought there, or added there with the registrar's nameservers pointed at Cloudflare). Until then it is
on its workers.dev address, and releases are published there.

Never set `DEV_LOGIN` on the deployed site: it lets anyone sign in as anyone.

## The waitlist

The front page is a waitlist: an email, and optionally what they'd build first, their dev board and whether they
have a 3D printer. Nothing about downloading GadgetForge is in any public page; the download page, the install
script and the list of releases open only with an invite. (The launcher's own `latest.txt` and the archives stay
reachable, since installed copies update through them.)

- `bash scripts/waitlist.sh stats`: counts, boards, printers and where people came from (`?ref=` on the link you
  post, e.g. `https://gadgetforge.app/?ref=reddit`, or the referring site)
- `bash scripts/waitlist.sh csv > list.csv`: everyone
- `bash scripts/waitlist.sh invite someone@example.com`: an invite link; send it yourself. It opens the download
  page for 90 days.
- The front page shows how many are waiting once there are at least `WAITLIST_SHOW_COUNT` (50).
- Everyone gets a private "take me off the list" link on the thanks page; it deletes their row.

`test/waitlist.py` runs the whole flow against `npm run dev`.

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
