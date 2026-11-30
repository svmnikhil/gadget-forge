# The community site and the download package

Written 2026-11-30. Part 1 is built (`community/`, `forge/community_site.py`). Part 2 is a design: nothing in it is
built yet.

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

## Part 2: the download package (design)

### What a maker does

1. In Claude Code: `/plugin install gadgetforge --marketplace saisturaga/gadgetforge-runner`. Once the plugin is in
   Anthropic's directory: Customize, Plugins, GadgetForge, in the Claude desktop app.
2. They say "forge a desk lamp with a dimmer knob".
3. The first time, GadgetForge says it is setting up (a few minutes, once) and opens its window when ready.

No clone, no `start.command`, no terminal for anyone who uses the Claude desktop app.

### What is in the package

The repository is both the marketplace and the plugin:

```
.claude-plugin/marketplace.json        lists one plugin, source ./plugin/gadgetforge
plugin/gadgetforge/
  .claude-plugin/plugin.json           name, displayName, version = the app's version, homepage = the community site
  .mcp.json                            the gadgetforge server: ${CLAUDE_PLUGIN_ROOT}/bin/launch
  bin/launch                           a short shell script (below)
  skills/forge-gadget/SKILL.md         the design workflow (exists)
  skills/bench-setup/SKILL.md          board, breadboard, printer (exists)
  skills/setup/SKILL.md                first run and "GadgetForge isn't working": runs forge_doctor
  skills/remix/SKILL.md                "remix <community address>": runs forge_remix (later)
  README.md
```

The plugin folder holds text only: no binaries, no Python. The app itself ships as a Python package
(`gadgetforge-X.Y.Z` wheel on the repository's GitHub releases, later PyPI) with two entry points:
`gadgetforge-mcp` (the tools Claude calls) and `gadgetforge` (the window).

### The launcher

`bin/launch` does three things, and nothing else:

1. Finds `uv` (Astral's Python installer), or downloads one pinned release from GitHub into GadgetForge's data
   folder and checks its SHA-256 before running it.
2. Runs `uv tool run --python 3.12 --from gadgetforge==<the plugin's version> gadgetforge-mcp`. uv fetches Python
   and the app the first time and reuses them after. The plugin and the app share one version number, so a
   plugin update is an app update.
3. Writes nothing to stdout itself: that is Claude's channel to the tools.

### Where things live on the Mac

`~/Library/Application Support/GadgetForge/`: the ideas repository, the local database and its MongoDB binary,
runs, proof photos and videos, brief pictures, downloaded tools. Today these paths hang off the code folder
(`ROOT / "data"`, `./ideas-repo`, in about eight places); they move behind one `data_dir()`. A developer checkout
keeps working: `GADGETFORGE_HOME` points the launcher at it, and the git self-updater stays for that case only.

### What is downloaded, and when

Only what the next step needs, from each tool's own publisher, at a pinned version:

| Piece | About | When | From |
|---|---|---|---|
| uv | 15 MB | first start | Astral's GitHub release, checksum checked |
| Python 3.12 | 30 MB | first start | uv's builds |
| The app and its core packages | 60 MB | first start | the GadgetForge release |
| MongoDB Community | 120 MB | first start (as today) | MongoDB's servers |
| The CAD modeller (solidcraft) | 300 MB | the first body gate | PyPI, as an optional extra |
| arduino-cli and the AVR core | 150 MB | the first firmware gate | Arduino's GitHub release |
| Node and avr8js | | used when present | not downloaded |

The sizes are estimates to measure on a clean Mac. A missing optional tool never fails a design: its check is
shown as not checked, as now. `forge_doctor` reports each piece and fixes what it can.

### Running on the maker's Claude plan, never an API key

The model works in two places. Neither uses an API key.

1. **In the maker's own Claude conversation**, in the desktop app or Claude Code. The plugin adds skills and local
   tools; Claude does the design in that conversation, on their plan. This is ordinary use of Claude.
2. **The crew the GadgetForge window starts** (Create New, the side pane, Carry on). The app runs the official
   `claude` command on the same Mac, signed in with the maker's own account, and removes any API key from its
   environment first, so it can never bill an API account.

Anthropic changed its terms in February and April 2026: sign-in tokens from Free, Pro and Max plans may not be
used in any other product, tool or service, and third-party tools can no longer use them. Guides written since describe
running the unmodified Claude Code command under your own login as allowed, which is what (2) does. I could not
read Anthropic's own legal page for this design. **Confirm (2) on that page before listing the plugin.** If it
is not allowed, the window stops starting crews: Create New and the side pane hand the conversation to Claude
("Continue in Claude") and everything runs as (1). The cost of that is the unattended forge from the window.

Plan limits apply in five-hour windows. Every run already records its usage; the window should show what a
forge used and warn before a long forge near the limit.

The swarm (epochs, the test user, benchmark projects) is a development tool and does not ship switched on: it
stays in the code behind `GF_SWARM=1`.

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

- A release bumps `plugin.json` and the app together. People with auto-update on, or who run
  `claude plugin update gadgetforge`, get both.
- Removing the plugin leaves the data folder; the setup skill tells people where it is if they want it gone.
- No telemetry. The window listens only on this computer (127.0.0.1). Nothing leaves the Mac except Share,
  part lookups, and the downloads above.

### Order of work

1. One `data_dir()` for every path, and the app packaged as a wheel with its two entry points.
2. `bin/launch`, `.mcp.json`, `marketplace.json`, and `forge_doctor` with the lazy downloads.
3. A release workflow that builds the wheel, attaches it to a GitHub release and bumps `plugin.json`.
4. Install on a clean macOS user account, start to first forge, and measure the downloads.
5. Confirm the terms question, then submit to the directory.
6. `forge_remix`, then turn on remixing on the site.

### Decisions only you can make

1. **Whose GitHub account holds the public package.** It is in `saisturaga/gadgetforge-runner` today. Installs are
   by that address, and renaming it later breaks existing installs.
2. **If the window may not start crews itself**: is "Continue in Claude" acceptable for v1?
3. **The community site's domain.**
4. **Windows and Linux**: macOS first (Apple silicon, then Intel) is assumed.
