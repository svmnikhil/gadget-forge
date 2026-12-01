# The community site and the download package

Written 2026-11-30. Both parts are built: the site in `community/` and `forge/community_site.py`; the package in
`plugin/gadgetforge/bin/launch`, `scripts/build_release.py`, `forge/paths.py` and `.github/workflows/release.yml`.

Both rest on the strategy settled earlier: GadgetForge is a free plugin, its data is open, and the moat is
distribution. The plugin is the tool; the community site is the product people find, share and come back to.

## Part 1: the community site (built)

```
 maker's Mac                                             Cloudflare
 ┌──────────────────────────────┐   Share (key)   ┌───────────────────────────────┐
 │ GadgetForge app              │ ──────────────▶ │ Worker: pages + /api          │
 │  card, parts, checks,        │   PUT listing   │  D1: makers, listings, media, │
 │  proof photos, 10 s video,   │   PUT media     │      stars, reports           │
 │  design folder (zip)         │   PUT design    │  R2: photos, videos, zips     │
 │                              │ ◀────────────── │                               │
 │ home search                  │  GET /api/...   │ visitors, search engines,     │
 └──────────────────────────────┘                 │ AI assistants read the pages  │
                                                  └───────────────────────────────┘
```

- **Makers sign in with GitHub** and make a key on the site. They paste it into the app (Account, Community). The
  app keeps it on the maker's computer and shows it back only as `gfk_…1234`.
- **Share publishes**: the listing (name, the idea in the maker's words, blurb, cost, complexity, parts with shops,
  every check as GadgetForge ran it, built, meter readings), then each proof file, then the design folder as a zip.
  Without a site connected, Share lists on this computer only, as before.
- **The site enforces the rules it can see**: one video of 10 seconds or less, read from the file; at least three
  photos; photos browsers can show (no HEIC). It shows a project only when all five rules are met. It cannot see
  the checks, "built" or the readings being true: the page says they were run or stated on the maker's computer,
  and the design zip lets anyone run the checks again.
- **Pages are made on the server**, with a sitemap and schema.org HowTo data (parts as supplies, cost, the maker),
  so each project is a page a search engine or an assistant can read and cite. This is the distribution.
- **Search in the app** reads the site when it is connected.
- **Stars and reports** need a sign-in. Reporting with the word `hide` as the admin takes a project down.

Tested: the upload rules (node), the app's publishing and search against a stand-in site (pytest), and a whole
maker session against the site running on Cloudflare's local runtime: sign in, make a key, publish from the app,
a 14 second video refused, a second video refused, HEIC refused, listed after the third photo, the design zip
served, range requests for Safari, stars, a cross-site post refused.

Not done: deploying it (needs your Cloudflare account, a GitHub OAuth app and a domain; steps in
`community/README.md`), rate limiting, an admin page, email, and the remix line (waits for the plugin, below).

**The licence is set to CC BY-SA 4.0** in `wrangler.jsonc` and shown on every page: anyone may build, change and
share a project, crediting the maker, and must share changes the same way. It was the earlier recommendation;
it needs a lawyer's read before launch.

## Part 2: the download package (built)

Decided 2026-11-30: the package lives in `svmnikhil/gadget-forge`; the window starts crews itself, on the
maker's plan; the site is `gadgetforge.app` (bought); macOS first (Apple silicon and Intel).

### What a maker does

1. In Claude Code: `/plugin marketplace add svmnikhil/gadget-forge`, then
   `/plugin install gadgetforge@gadgetforge`. (Optional, ahead of time: `curl -fsSL https://gadgetforge.app/install.sh | bash`.)
2. Says "forge a desk lamp". The first start downloads the newest release, checks its checksum, and sets up
   Python and the libraries with uv: about 11 seconds on a fast connection with nothing cached, longer at home.
   MongoDB (about 120 MB) downloads on first use, as before.
3. From then on, a new release installs in the background the next time Claude starts the plugin; the version
   already installed keeps working, and the new one takes over on the following start.

### What is in the package

- **The plugin** (from the repo, which is its own marketplace: `.claude-plugin/marketplace.json`):
  `plugin/gadgetforge` with the skills, `.mcp.json` and `bin/launch`. `plugin.json` has no version on purpose:
  Claude Code's docs say a version pins users to it until it changes, so without one, updates follow the repository
  and skill changes reach people. (`claude plugin validate` warns about the missing version; that is expected.)
- **A release** (from the site): `gadgetforge-<version>.tar.gz`, the code at one commit minus tests, docs, demos
  and the site, plus `VERSION`, `COMMIT` and `requirements.lock` (every library pinned with its hash). About
  1.5 MB. The same commit always builds the same bytes.

### The launcher (`bin/launch`)

- `mcp` (what Claude runs), `viewer`, `prepare`, `where`.
- Installs uv 0.11.32, checked against its published checksum, into the data folder; uv brings Python 3.12. No
  system Python, Homebrew or Xcode tools needed.
- Reads `/api/releases/latest.txt` (or `GF_VERSION`), downloads, checks the SHA-256 the site recorded, unpacks
  into `versions/<v>/`, installs the locked libraries with `--require-hashes`, checks the code imports, and only
  then marks it ready. A failed or interrupted install is never run; the previous version stays.
- Never keeps Claude waiting past its start-up limit: an update installs behind the running version; a first
  install waits 25 seconds, then answers with a small stand-in server whose one tool tells the person setup is
  still running and to reconnect.
- Offline, it starts the last version that installed. Keeps the newest three versions.
- One viewer per computer: a newer version asks the running viewer to step aside (`/app/quit`), which it refuses
  while a crew is working; then the newer one takes over at the next start.
- A developer checkout (`~/Desktop/code/gadgetforge-runner` with its `.venv`, or `GADGETFORGE_HOME`) is used
  instead; `GF_PACKAGED=1` forces the installed versions.

### Where things live on the Mac

`~/Library/Application Support/GadgetForge` (`GF_HOME`): `data/` (database, runs, proof media, logs),
`ideas-repo/` (designs), `.mongodb/`, `.env`, `versions/`, `bin/uv`, `python/`, `cache/`. In a checkout,
everything stays in the checkout as before (`forge/paths.py`).

### Releases: every push to main

`.github/workflows/release.yml` deploys the site, runs the tests, builds the release, uploads it with
`GF_RELEASE_TOKEN`, downloads it back to check it, and keeps a second copy as a GitHub release. The site stores
each release for good in R2; `GET /api/releases` (admin only) lists every one with its date, change, commit, size and checksum. A
version is never replaced; a bad one can be withdrawn (still listed and downloadable, never offered as latest).

### Running on the maker's Claude plan, never an API key

1. **In the maker's own Claude Code conversation**: the skills and local tools; ordinary use of Claude.
2. **The crews the GadgetForge window starts** (Create New, the side pane, Carry on): the window runs the
   `claude` command the maker installed and signed in to, unmodified, on the same Mac. Before it starts, every
   setting that would bill elsewhere is removed: `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, and the Bedrock,
   Vertex and Foundry switches. GadgetForge never reads, stores or passes on the sign-in itself.

Still open: Anthropic's legal page on plan sign-ins in other tools could not be read for this. What (2) does
(the official command, the person's own login, on their own computer) is the pattern reported as allowed;
confirm on the page before submitting to Anthropic's directory.

Plan limits apply in five-hour windows. Every run already records its usage; the window should show what a
forge used and warn before a long forge near the limit (not built yet).

The swarm is a development tool and does not ship switched on: it stays behind `GF_SWARM=1`.

### Anthropic's directory

- Expect a human review: the plugin fetches packages at install time.
- Keep money out of the plugin: Share publishes to the community site, and anything that earns (parts referral
  links, sponsored builds) lives on the site, never in the plugin.
- Local tools load in Claude Code and in Cowork running on the maker's computer. On claude.ai in a browser the
  skills appear but the tools do not; the setup skill says so in one line instead of failing.
- Listing gives install and usage analytics, and Team and Enterprise admins can install it for a whole team.

### Remix (designed, not built)

`forge_remix(address)` takes a community project's address, downloads its design zip (from the community site
only), and starts a new idea from it on the maker's bench: `idea.md` credits the original maker and links it, as
the licence requires, and every gate runs again, because the remixer's board and parts may differ. When this
ships, `REMIX_READY` turns on the remix line on project pages.

### Updates and removal

- Updates are automatic, as above. To stay on a version: `GF_VERSION=<version>` in the plugin's environment.
- Removing the plugin leaves the data folder. `bash bin/launch where` prints it.
- No telemetry. The window listens only on this computer (127.0.0.1). Nothing leaves the Mac except Share, part
  lookups and the downloads above.

### Still to do

1. Set up Cloudflare, the domain and the GitHub secrets (`community/README.md`), then merge to `main`.
2. Make the repository public, so others can add it as a marketplace.
3. Install on a clean macOS user account, start to first forge, and time it.
4. Commit `tests/data/tray.json` (it was hidden by the `data/` ignore rule, now `/data/`); until then the release
   workflow skips the four Solidcraft body tests and says so.
5. Confirm the terms question, then submit to the directory.
6. `forge_remix`, then turn on remixing on the site.
