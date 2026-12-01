// Pages, rendered on the server so every project is a page a search engine and an AI assistant can read.
// The look is the GadgetForge app's: the same paper, ink, ember and bench green, the same two typefaces.

export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
export const money = (v) => (v == null ? null : "$" + Number(v).toFixed(2));
const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;

export function page({ title, desc = "", body, me, url, image, jsonld, home = false, noindex = false, bare = false }) {
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${esc(title)}</title><meta name="description" content="${esc(desc)}">
${noindex ? '<meta name="robots" content="noindex">' : ""}
${url ? `<link rel="canonical" href="${esc(url)}"><meta property="og:url" content="${esc(url)}">` : ""}
<meta property="og:title" content="${esc(title)}"><meta property="og:description" content="${esc(desc)}"><meta property="og:type" content="website">
${image ? `<meta property="og:image" content="${esc(image)}"><meta name="twitter:card" content="summary_large_image">` : ""}
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,700&family=Instrument+Sans:wght@400;500;600&display=swap">
<link rel="stylesheet" href="/site.css">
${jsonld ? `<script type="application/ld+json">${JSON.stringify(jsonld).replace(/</g, "\\u003c")}</script>` : ""}
</head><body class="${home ? "at-home" : ""}">
<header class="bar"><a class="brand" href="/"><i></i>GadgetForge</a><span class="grow"></span>
${bare ? "" : me ? `<a class="acct" href="/m/${esc(me.login)}" title="Your projects">${me.avatar ? `<img src="${esc(me.avatar)}" alt="">` : esc(me.login[0].toUpperCase())}</a>`
    : `<a class="btn ghost sm" href="/signin">Sign in</a>`}</header>
<main>${body}</main>
<footer><span>© ${new Date().getUTCFullYear()} GadgetForge</span><span>Projects shared here are ${esc(globalThis.__license || "CC BY-SA 4.0")}: build them, change them, credit the maker.</span></footer>
<script src="/site.js" defer></script></body></html>`;
}

function mediaSlides(l) {
  const M = l.media || [];
  if (!M.length) return `<span class="nopic">No pictures yet</span>`;
  return M.map((m, n) => `<figure class="slide${n ? "" : " on"}" data-n="${n}">${m.kind === "video"
    ? `<video src="/media/${esc(m.r2key)}" muted loop playsinline preload="metadata" data-autoplay aria-label="Video of ${esc(l.name)} working"></video>`
    : `<img src="/media/${esc(m.r2key)}" alt="${esc(l.name)}, built by ${esc(l.maker)}" loading="lazy" draggable="false">`}
    <figcaption class="mwhat">${m.kind === "video" ? `Built, ${Math.round(m.seconds || 0)} s video` : "Built"}</figcaption></figure>`).join("")
    + (M.length > 1 ? `<button class="mnav prev" aria-label="Previous picture">‹</button><button class="mnav next" aria-label="Next picture">›</button><span class="mcount" aria-live="polite">1 of ${M.length}</span>` : "");
}

export function card(l) {
  return `<article class="card"><header><h3 class="cname"><a href="/p/${l.id}-${esc(l.slug)}" title="${esc(l.brief || l.name)}">${esc(l.name)}</a></h3><span class="by">by ${esc(l.maker)}</span></header>
  <div class="cbody"><div class="media" tabindex="0">${mediaSlides(l)}</div>
  <div class="cside"><p class="blurb">${esc(l.blurb || "")}</p>
  <div class="cfacts"><span>${l.cost != null ? money(l.cost) + " total" : "Cost not known"}</span>${l.complexity ? `<span>${esc(l.complexity)} build</span>` : ""}<span class="stars" title="Stars">★ ${l.stars || 0}</span></div></div></div></article>`;
}

export function homePage({ listings, q, me, origin }) {
  const body = `<section class="home"><h1>GadgetForge</h1>
  <p class="lede">Gadgets designed with GadgetForge and then built for real. Every one comes with its parts list, its checks and a video of it working.</p>
  <form class="search" action="/" method="get"><input type="search" name="q" value="${esc(q || "")}" placeholder="Search projects" aria-label="Search projects"><button class="btn">Search</button></form>
  ${listings.length ? `<div class="cards">${listings.map(card).join("")}</div>`
    : `<p class="empty">${q ? `Nothing matches “${esc(q)}” yet.` : "No projects yet."} <a href="/get">Build the first one with GadgetForge</a>.</p>`}
  </section>`;
  return page({ title: q ? `${q} · GadgetForge projects` : "GadgetForge: gadgets designed with AI and built for real", desc: "Open hardware projects designed with GadgetForge and built by makers, each with parts, checks and a video of it working.",
    body, me, url: origin + "/" + (q ? `?q=${encodeURIComponent(q)}` : ""), home: true });
}

export function projectPage({ l, me, origin, starred, remix, hasDesign }) {
  const checks = l.checks || [], passed = checks.filter((c) => c.ok).length;
  const proof = [
    [checks.length > 0 && passed === checks.length, `Checked by GadgetForge: ${plural(passed, "check", "checks")} passed`,
      hasDesign ? "Run on the maker's computer when the design was made. The design files below let anyone run them again." : "Run on the maker's computer when the design was made."],
    [!!l.built, "Built by the maker", "The maker says this exact design was built, and the video and photos show it."],
    [l.readings_of === 0 || l.readings_done >= l.readings_of, l.readings_of ? `Meter readings: ${l.readings_done} of ${l.readings_of}` : "No meter readings needed", "Measured on the real build, step by step."],
  ];
  const parts = l.parts || [];
  const total = parts.reduce((a, p) => a + (Number(p.cost) || 0), 0);
  const url = `${origin}/p/${l.id}-${l.slug}`;
  const firstPhoto = (l.media || []).find((m) => m.kind === "photo");
  const body = `<article class="project">
  <div class="phero"><div class="media big" tabindex="0">${mediaSlides(l)}</div>
  <div class="pside"><h1>${esc(l.name)}</h1><p class="by">by <a href="/m/${esc(l.maker)}">${esc(l.maker)}</a></p>
    <p class="blurb">${esc(l.blurb || "")}</p>
    <div class="cfacts"><span>${l.cost != null ? money(l.cost) + " total" : "Cost not known"}</span>${l.complexity ? `<span>${esc(l.complexity)} build</span>` : ""}<span>${plural(parts.length, "part", "parts")}</span></div>
    <ul class="proof">${proof.map(([ok, what, why]) => `<li class="${ok ? "ok" : ""}"><i></i><span><b>${esc(what)}</b><em>${esc(why)}</em></span></li>`).join("")}</ul>
    <div class="row"><form method="post" action="/p/${l.id}/star"><button class="btn ${starred ? "go2" : "ghost"}">${starred ? "★ Starred" : "☆ Star"} · ${l.stars || 0}</button></form>
    <a class="btn" href="#remix">Build it</a></div></div></div>
  ${l.brief ? `<section><h2>The idea, as the maker wrote it</h2><blockquote>${esc(l.brief)}</blockquote></section>` : ""}
  <section><h2>Parts</h2>${parts.length ? `<table class="parts"><thead><tr><th>Part</th><th>Qty</th><th>Shop</th><th class="r">Cost</th></tr></thead><tbody>
    ${parts.map((p) => `<tr><td>${esc(p.name)}</td><td>${esc(p.qty || 1)}</td><td>${p.url ? `<a href="${esc(p.url)}" rel="nofollow noopener" target="_blank">${esc(p.vendor || "Shop")}</a>` : esc(p.vendor || "")}</td><td class="r">${money(p.cost) || "?"}</td></tr>`).join("")}
    </tbody><tfoot><tr><td colspan="3">Total</td><td class="r">${money(total)}</td></tr></tfoot></table>` : `<p class="dim">The maker did not share a parts list.</p>`}</section>
  <section><h2>The checks</h2>${checks.length ? `<ul class="checks">${checks.map((c) => `<li class="${c.ok ? "ok" : "bad"}">${esc(c.name)}</li>`).join("")}</ul>
    <p class="dim">GadgetForge ran these on the maker's computer${l.design_sha ? ` against design ${esc(String(l.design_sha).slice(0, 10))}` : ""}${l.app_version ? `, GadgetForge ${esc(l.app_version)}` : ""}.</p>` : `<p class="dim">No checks were shared.</p>`}</section>
  <section id="remix"><h2>Build or remix it</h2>
    ${hasDesign ? `<p><a class="btn ghost" href="/p/${l.id}/design.zip" download>Download the design</a></p><p class="dim">The design folder: wiring, firmware, the printable body and every check's record.</p>` : `<p class="dim">The maker has not shared the design files yet. The parts list above is everything you need to buy.</p>`}
    ${remix && hasDesign ? `<p>With GadgetForge in Claude, ask for it by its address. The crew starts from this design, on your bench, and you can change anything.</p><pre class="cmd"><code>${esc(remix)}</code></pre>` : ""}
    <p class="dim">Want to design your own? <a href="/">Join the GadgetForge waitlist</a>.</p></section>
  <form class="report" method="post" action="/p/${l.id}/report"><details><summary>Report this project</summary><textarea name="reason" required placeholder="What is wrong with it?"></textarea><button class="btn ghost sm">Send report</button></details></form>
  </article>`;
  const jsonld = { "@context": "https://schema.org", "@type": "HowTo", name: l.name, description: l.blurb || l.brief || "", url,
    author: { "@type": "Person", name: l.maker }, license: "https://creativecommons.org/licenses/by-sa/4.0/",
    ...(l.cost != null ? { estimatedCost: { "@type": "MonetaryAmount", currency: "CAD", value: Number(l.cost).toFixed(2) } } : {}),
    supply: parts.map((p) => ({ "@type": "HowToSupply", name: p.name, requiredQuantity: p.qty || 1 })),
    ...(firstPhoto ? { image: `${origin}/media/${firstPhoto.r2key}` } : {}) };
  return page({ title: `${l.name} by ${l.maker} · GadgetForge`, desc: l.blurb || l.brief || "", body, me, url, image: firstPhoto && `${origin}/media/${firstPhoto.r2key}`, jsonld });
}

export function makerPage({ maker, listings, drafts, me, origin }) {
  const mine = me && me.login === maker.login;
  const body = `<section class="home narrow"><h1 class="h2">${esc(maker.name || maker.login)}</h1><p class="by">${esc(maker.login)} · ${plural(listings.length, "project", "projects")}</p>
  ${mine ? `<p class="row"><a class="btn ghost sm" href="/key">Connect GadgetForge</a><a class="btn ghost sm" href="/signout">Sign out</a></p>` : ""}
  ${mine && drafts.length ? `<h2>Not listed yet</h2><ul class="drafts">${drafts.map((d) => `<li><b>${esc(d.name)}</b><span>${esc(d.missing.join(", "))}</span></li>`).join("")}</ul>` : ""}
  ${listings.length ? `<div class="cards">${listings.map(card).join("")}</div>` : `<p class="empty">No projects listed yet.</p>`}</section>`;
  return page({ title: `${maker.login} · GadgetForge`, desc: `Projects built by ${maker.login} with GadgetForge.`, body, me, url: `${origin}/m/${maker.login}` });
}

function size(bytes) {
  return bytes >= 1e6 ? `${(bytes / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1e3))} KB`;
}

function day(t) {
  return new Date(t * 1000).toLocaleDateString("en-CA", { year: "numeric", month: "short", day: "numeric", timeZone: "UTC" });
}

function versionRows(releases, source) {
  return releases.map((r) => `<tr${r.withdrawn ? ' class="withdrawn"' : ""}>
    <td class="v"><a href="${esc(r.url)}" download>${esc(r.version)}</a>${r.withdrawn ? '<span class="tag">Withdrawn</span>' : ""}
      <code class="sum" title="SHA-256 ${esc(r.sha256)}">sha256 ${esc(r.sha256.slice(0, 12))}…</code></td>
    <td class="what">${r.subject ? esc(r.subject) : ""} <a class="sha" href="https://github.com/${esc(source)}/commit/${esc(r.commit)}" title="The commit this version was built from">${esc(r.commit.slice(0, 7))}</a></td>
    <td class="when">${esc(day(r.created))}</td>
    <td class="num">${esc(size(r.bytes))}</td></tr>`).join("");
}

export function getPage({ me, source, origin, latest, releases = [], invite = "" }) {
  const body = `<section class="home narrow get"><h1 class="h2">Get GadgetForge</h1>
  <p class="lede">GadgetForge is a free plugin for Claude. Describe a gadget and a crew of AI engineers designs it for the dev board you own: wiring, firmware and a printable body, each checked before you build it.</p>
  <h2>What you need</h2><ul class="plain"><li>A Mac, Apple silicon or Intel. Windows and Linux are not supported yet.</li><li>A paid Claude plan (Pro or Max). GadgetForge's crews run on your plan's usage, never on an API key.</li><li>Claude Code, signed in: run <code>claude</code> once in Terminal.</li></ul>
  <h2>Install</h2><p>In Claude Code, run:</p>
  <pre class="cmd"><code>/plugin marketplace add ${esc(source)}
/plugin install gadgetforge@gadgetforge</code></pre>
  <p>Then say “forge a desk lamp with a dimmer knob”. The first start downloads ${latest ? `GadgetForge <strong>${esc(latest.version)}</strong>` : "GadgetForge"}, checks it against the checksum below and sets up its tools, which takes a few minutes once. New versions install themselves the same way.</p>
  ${latest ? `<p>To set up ahead of time instead, run this in Terminal:</p><pre class="cmd"><code>curl -fsSL "${esc(origin)}/install.sh?invite=${esc(invite)}" | bash</code></pre>` : ""}
  <h2>Share what you build</h2><p>${me ? `<a class="btn" href="/key">Connect GadgetForge to your account</a>` : `<a class="btn" href="/signin">Sign in with GitHub</a>, then connect GadgetForge to your account.`} Your project is listed once it has a video of it working and three photos.</p>
  <h2 id="versions">Every version</h2>
  ${releases.length ? `<p>Each change to GadgetForge is published here as it is made, and every earlier version stays. To stay on one, put <code>GF_VERSION=&lt;version&gt;</code> in the plugin's environment.</p>
  <div class="versions-wrap"><table class="versions"><thead><tr><th>Version</th><th>Change</th><th>Published</th><th class="num">Size</th></tr></thead>
  <tbody>${versionRows(releases, source)}</tbody></table></div>` : `<p>No version has been published yet.</p>`}</section>`;
  return page({ title: "Get GadgetForge", desc: "Your invite to GadgetForge.", body, me, noindex: true });
}

export function keyPage({ me, key }) {
  const body = `<section class="home narrow"><h1 class="h2">Connect GadgetForge</h1>
  ${key ? `<p>Paste this key into GadgetForge, under Account, Community. It is shown once; make a new one if you lose it.</p><pre class="cmd key"><code>${esc(key)}</code></pre>`
    : `<p>GadgetForge publishes your projects to this site with a key that belongs to your account. Making a new key stops the old one.</p>
       <form method="post" action="/key"><button class="btn">Make a key</button></form>`}</section>`;
  return page({ title: "Connect GadgetForge", body, me, noindex: true });
}

export function signinPage({ dev, next }) {
  const body = `<section class="home narrow"><h1 class="h2">Sign in</h1>
  ${dev ? `<form method="post" action="/signin"><input type="hidden" name="next" value="${esc(next || "/")}"><label>GitHub login (local test only)<input name="login" required></label><button class="btn">Sign in</button></form>`
    : `<p><a class="btn" href="/auth/github?next=${encodeURIComponent(next || "/")}">Sign in with GitHub</a></p>`}</section>`;
  return page({ title: "Sign in · GadgetForge", body, noindex: true });
}

export function messagePage({ title, text, me, status = 200 }) {
  return { html: page({ title, body: `<section class="home narrow"><h1 class="h2">${esc(title)}</h1><p>${esc(text)}</p><p><a href="/">Back to projects</a></p></section>`, me, noindex: true }), status };
}

// ---------------------------------------------------------------- the waitlist

const BOARDS = ["Arduino Uno", "Arduino Nano", "ESP32", "Raspberry Pi Pico", "Something else", "Not sure yet"];

// Real designs from the crew, each a recording of the app's own 3D view.
const GADGETS = [
  { name: "Pocket Pong", video: "/pocket-pong.mp4", poster: "/pocket-pong-poster.jpg",
    alt: "The Pocket Pong console as GadgetForge designed it: the 3D view turns round its case, moves in on the screen, and the simulated firmware shows the paddles centred, moved up and moved down as each button test runs.",
    specs: [["Draws", "80 mA"], ["Case", "91 × 75 × 35 mm"], ["Wires", "19"], ["Parts", "$15.85"]] },
  { name: "Focus Timer", video: "/focus-timer.mp4", poster: "/focus-timer-poster.jpg",
    alt: "The Focus Timer as GadgetForge designed it: the 3D view turns all the way round its printed case, with the board, screen, knob, buzzer and wires inside, then hides the case to show the electronics and puts it back.",
    specs: [["Draws", "18 mA"], ["Case", "103 × 126 × 40 mm"], ["Wires", "19"], ["Parts", "$28.00"]] },
];

const CHEVRON = (d) => `<svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true"><path d="${d}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>`;

function gadgetCarousel() {
  const n = GADGETS.length;
  return `<section class="wl-shot wl-carousel" aria-roledescription="carousel" aria-label="Gadgets the crew designed">
      ${GADGETS.map((g, i) => `<figure class="wl-slide${i ? "" : " on"}" aria-roledescription="slide" aria-label="${i + 1} of ${n}: ${esc(g.name)}"${i ? " hidden" : ""}>
        <video class="wl-video" muted playsinline${i ? ' preload="none"' : ' autoplay loop preload="auto"'} poster="${g.poster}" width="800" height="532" aria-label="${esc(g.alt)}">
          <source src="${g.video}" type="video/mp4"></video>
        <figcaption>
          <span class="wl-name">${esc(g.name)}</span><span class="wl-by">designed by the crew</span>
          <dl class="wl-specs">${g.specs.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
        </figcaption>
      </figure>`).join("")}
      <div class="wl-nav">
        <button class="wl-arrow" type="button" data-step="-1" aria-label="Previous gadget">${CHEVRON("M15 5l-7 7 7 7")}</button>
        <span class="wl-dots">${GADGETS.map((g, i) => `<button class="wl-dot" type="button" data-to="${i}" aria-label="Show ${esc(g.name)}" aria-current="${i ? "false" : "true"}"></button>`).join("")}</span>
        <button class="wl-arrow" type="button" data-step="1" aria-label="Next gadget">${CHEVRON("M9 5l7 7-7 7")}</button>
      </div>
    </section>`;
}

export function waitlistPage({ origin, count = null, error = null, form = null, ref = null }) {
  const v = (k) => (form ? String(form.get(k) || "") : "");
  const body = `<div class="wl">
  <section class="wl-hero">
    <div class="wl-copy">
      <h1>Describe a gadget. Get one you can build.</h1>
      <p class="wl-lede">Wiring, firmware and a printable case, designed for the board on your desk and checked before you build.</p>
      <form class="wl-form" method="post" action="/waitlist" novalidate>
        ${error ? `<p class="wl-error" role="alert" id="wl-err">${esc(error)}</p>` : ""}
        <div class="wl-email">
          <label for="wl-e">Email</label>
          <div class="wl-row"><input id="wl-e" name="email" type="email" autocomplete="email" inputmode="email" required value="${esc(v("email"))}"${error ? ' aria-invalid="true" aria-describedby="wl-err"' : ""}>
          <button class="wl-go" type="submit">Join the waitlist</button></div>
        </div>
        <fieldset class="wl-more"><legend>Help me make the right thing <span>(optional)</span></legend>
          <label for="wl-b">What would you build first?</label>
          <textarea id="wl-b" name="build" rows="2" maxlength="600" placeholder="A plant sensor that tells me when to water">${esc(v("build"))}</textarea>
          <div class="wl-pair">
            <div><label for="wl-d">Your dev board</label>
              <select id="wl-d" name="board"><option value="">Choose one</option>${BOARDS.map((b) => `<option${v("board") === b ? " selected" : ""}>${esc(b)}</option>`).join("")}</select></div>
            <div role="radiogroup" aria-labelledby="wl-p-l"><span class="wl-label" id="wl-p-l">Do you have a 3D printer?</span>
              <div class="wl-chips">${[["yes", "Yes"], ["not-yet", "Not yet"], ["no", "No"]].map(([k, t]) => `<label class="wl-chip"><input type="radio" name="printer" value="${k}"${v("printer") === k ? " checked" : ""}><span>${t}</span></label>`).join("")}</div></div>
          </div>
          <label class="wl-check"><input type="checkbox" name="updates" value="1"${v("updates") ? " checked" : ""}><span>Also send me the occasional update on what's being built</span></label>
        </fieldset>
        <input class="wl-trap" type="text" name="website" tabindex="-1" autocomplete="off" aria-hidden="true">
        ${ref ? `<input type="hidden" name="ref" value="${esc(String(ref).slice(0, 60))}">` : ""}
        <p class="wl-fine">${count ? `${count.toLocaleString("en-US")} makers are on the list. ` : ""}Invite-only for now. I'll email you when your spot opens, and never share your address.</p>
      </form>
    </div>
    ${gadgetCarousel()}
  </section>
  <section class="wl-more-about" aria-label="Why GadgetForge">
    <div class="wl-safe">
      <h2>Checked before you plug it in</h2>
      <ul class="wl-checks">
        <li><span class="wl-tick" aria-hidden="true"></span><strong>Power</strong><span>never more than your board can supply</span></li>
        <li><span class="wl-tick" aria-hidden="true"></span><strong>Wiring</strong><span>every connection traced, pin to pin</span></li>
        <li><span class="wl-tick" aria-hidden="true"></span><strong>Firmware</strong><span>compiled and run in a simulator</span></li>
        <li><span class="wl-tick" aria-hidden="true"></span><strong>Fit</strong><span>every part fits the case before you print</span></li>
      </ul>
      <p class="wl-small">Anything it can't check is flagged, never hidden.</p>
    </div>
    <div class="wl-share">
      <h2>Made to be shared</h2>
      <p>Post your build with photos and a short video. Anyone can build it, change it and credit you.</p>
    </div>
  </section>
</div>`;
  return page({ title: "GadgetForge: join the waitlist", desc: "Describe a gadget and a crew of AI engineers designs it for the dev board you own: wiring, firmware and a printable case, each checked before you build. Join the waitlist.",
    body, url: origin + "/", image: origin + "/pocket-pong-poster.jpg", bare: true, home: false });
}

export function thanksPage({ origin, place, token }) {
  const body = `<section class="wl wl-done">
  <h1>You're on the list.</h1>
  <p class="wl-lede">I'll email you when your spot opens. If you know someone who'd build with GadgetForge, send them <strong>gadgetforge.app</strong>.</p>
  <p><button class="wl-copy-link" type="button" data-copy="${esc(origin)}/?ref=friend">Copy the link</button></p>
  ${token ? `<p class="wl-fine">Changed your mind? <a href="/waitlist/leave?t=${esc(token)}">Take me off the list</a>. Keep this page if you might want that later.</p>` : ""}
  </section>`;
  return page({ title: "You're on the GadgetForge waitlist", body, bare: true, noindex: true });
}

export function leavePage({ token = null, done = false }) {
  const body = `<section class="wl wl-done">${done
    ? `<h1>You're off the list.</h1><p class="wl-lede">Your email and answers are deleted.</p>`
    : token
      ? `<h1>Leave the waitlist?</h1><p class="wl-lede">This deletes your email and your answers.</p>
         <form method="post" action="/waitlist/leave?t=${esc(token)}"><button class="wl-go" type="submit">Take me off the list</button></form>`
      : `<h1>That link doesn't work.</h1><p class="wl-lede">It may have been used already. <a href="/">Back to GadgetForge</a></p>`}</section>`;
  return page({ title: "Leave the GadgetForge waitlist", body, bare: true, noindex: true });
}
