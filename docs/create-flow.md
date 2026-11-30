# Home page, the create flow and community projects

Written 2026-11-29 on branch `create-flow` (from `crew-v2` at `d8710c1`). This is Steve's record of these screens:
what Nikhil asked for, what is built, what each open-source piece is, and what is still open.

## What was asked

Wireframes: `docs/wireframes/home.png`, `docs/wireframes/create-flow.png`.

1. A new project must promote creativity. The brief field tidies word-vomit into a structured prompt, and takes a spoken monologue.
2. A community page. A valid submission proves it works: one completely built prototype, videos and pictures.
3. A YouTube tool: transcript, ads skipped, screenshots.
4. A Reddit thread reader.
5. Research: how community sites earn money, and the case for and against a subscription.

## What is built

| Screen | What it does | Code |
|---|---|---|
| Home | The name, a search of community projects, Create New, an account circle, a card per project (name, by, pictures of design and proof, one line, cost, complexity, a star on community projects). The crew's own forges stay in the same list. | `api/static/index.html`, `forge/cards.py`, `GET /cards` |
| Create, page 1 | A notebook page: the brief, + images, + youtube, + reddit thread, Talk it through, Tidy my words, Cancel, Start. A draft survives a reload. | `forge/brief.py`, `POST /brief` |
| Create, pages 2 to N | The existing design choices screen as notebook pages. The crew member speaks, quotes the user's words when the question comes from them, offers tiles, and takes a reply in words. | `forge/choices.py`, `POST /jobs/{id}/choices` |
| Share | The five requirements for a community listing, each with what is there, and where proof is added. | `forge/community.py`, `/ideas/{slug}/share` |

### Rules that code holds

- **Tidy adds nothing.** The tidy version is laid out under seven fixed headings. Code refuses it if it holds a number the user did not write, or more than 12% words they did not write. A refused version is never shown as theirs.
- **Reference is not instruction.** Attached material reaches the crew in `forge_brief` as `reference_material`, at the choices and goal-spec gates only, under a header saying it is information and the user's words win. A video is cut at 9,000 characters and a thread at 6,000.
- **A quote is the user's words.** A decision's `about` must appear in the idea, ignoring case and punctuation, at most 12 words.
- **Words ride with a pick.** A reply in words is saved beside the pick and shown to every later gate as `said`. With no tile picked, the crew pick is used and recorded as defaulted.
- **A listing needs five things:** the design on main with every check passed and none stale; the maker's statement that one complete prototype of exactly this design was built; one video; three photos; every meter reading from the Test steps.
- **Complexity is a count:** parts placed + wires run + pieces printed. Up to 12 is Simple, up to 28 Moderate, above that Involved.
- **Unknown is shown as unknown:** a cost with any unpriced part is "cost not known yet".

## Open-source pieces

| Job | Piece | Licence | How it plugs in | Limit |
|---|---|---|---|---|
| Transcript | `jdepoix/youtube-transcript-api` | MIT | `pip`, one call, no key | Uses an undocumented YouTube interface, so it can break. Fine from a home computer; cloud addresses get blocked, which matters if Gadget Forge is ever hosted. |
| Skip ads | SponsorBlock API (`ajayyy/SponsorBlock`) | Data is CC BY-NC-SA 4.0 | One HTTPS call by hash prefix, no key | Non-commercial. A paid Gadget Forge needs the author's permission or must drop it. Only covers videos its viewers marked. It removes sponsor reads inside the video; YouTube's own ad breaks are never in the captions. |
| Screenshot | `yt-dlp` (Unlicense) + `ffmpeg` | Unlicense; LGPL/GPL | Two commands, one frame at a second | Both must be on the computer (`brew install yt-dlp ffmpeg`). YouTube's terms do not allow downloading; one frame for the user's own brief is the smallest use, but it is still theirs to accept. |
| Reddit thread | Reddit's Data API, read directly | Reddit's terms | The user's own free app key in `.env`; the public address is tried first | Reddit often refuses the public address. The free key is for personal use; a commercial product needs an agreement with Reddit. `praw` (BSD) is the standard wrapper if more than one call is ever needed. |
| Dictation | The browser's Web Speech API | Built in | No install | Works in Chrome and Safari. Chrome sends the audio to Google. A local `whisper.cpp` (MIT) is the private alternative, not built. |

Looked at and not used: `yt-dlp`'s own caption download (slower than the transcript library for text alone); Reddit MCP servers (`karanb192/reddit-mcp-buddy`, `jordanburke/reddit-mcp-server`, both MIT), which suit a chat session, where Gadget Forge needs a plain function its viewer can call; hosted scrapers (Apify and the like), which cost money per read and work around Reddit's terms.

## How community sites earn money

| Site | Owner | How it earns | What makers get |
|---|---|---|---|
| Printables | Prusa (printers, filament) | The site sells Prusa hardware. Takes 10% of Club memberships and 20% of Store sales. | Prusameters, redeemable for filament and printers; Club and Store income. |
| MakerWorld | Bambu Lab (printers) | The site sells Bambu hardware. Takes 10% of commercial-licence memberships and 10% of crowdfunding. | Points; only Exclusive points turn into cash. Licence memberships. Crowdfunding. |
| Thingiverse | MyMiniFactory since 2026 | Adverts. | Nothing so far. |
| Cults3D | Independent | 20% of each file sale. | 80% of the sale. |
| Thangs | Shapeways | 15 to 30% of file sales, 14% of memberships, a $14.99 a month bundle. | The rest. |
| Instructables | Autodesk | Sponsored contests and adverts before Autodesk bought it; a paid Pro tier from 2009 that users resented for locking features. Autodesk now carries it for the audience. | Contest prizes. |
| Hackster | Avnet (parts distributor) | Chip makers pay for contests and branded pages. Avnet sells the parts. | Prizes, free hardware. |
| Blueprint (the rival) | Venture-funded | Subscription: free with 10 designs a week, Pro $20 a month, Ultra $200 a month. | A community of projects to browse; no payout. |

The pattern: the community page itself is almost never what is charged for. It is free, and it earns by sending people to something else the owner sells (printers, parts, sponsors' products) or by taking a cut when makers sell to each other.

## A subscription for Gadget Forge

For:
- Blueprint has set the price people expect: $20 a month.
- Money that arrives every month, in step with the cost of running the crew.
- A free tier with a paid one keeps the community open while charging the heavy users.

Against:
- Today the crew runs on the user's own Claude plan and the app on their own computer. There is nothing hosted to charge for; a subscription means building accounts, hosting and billing first, and then paying for the model yourself.
- Makers build a few gadgets a year. A monthly fee fits badly; they subscribe, build, cancel.
- Three pieces in use are free for non-commercial use only: SponsorBlock's data, Reddit's free key, and YouTube reading. Charging puts all three in question.
- A paywall in front of a community starves it. Instructables is the cautionary tale.
- The corpus was declared an open data project. Charging for access to it contradicts that.

What fits better, in order of how little it disturbs: a cut of parts bought through the Shop page's vendor carts (the Hackster and Printables pattern: the community sends buyers to parts); sponsored builds, where a vendor pays for a contest on its board; kits of a verified community project; and, later, a paid tier for teams who need private projects and hosted crews.

## Not built, or not proven

- The community list lives in this computer's database. There is no shared server, so nobody else sees a listing yet.
- The crew cannot see pictures. They are kept and shown; the page says so.
- The check counts proof; it cannot tell whether a video shows the gadget working.
- Nothing read YouTube, SponsorBlock or Reddit for real here: this build machine has no route to them. The readers are tested against recorded answers.
- Dictation was not heard working: it needs a real browser and a microphone.
- Tidy was tested with a stand-in for Claude Code.
- A reply in words cannot yet make the crew offer new tiles.
- The pages were looked at in a browser at desktop width with made-up projects; not at phone width.

## Brainstorm notes (product-brainstorming, 2026-11-29)

Kept here so the thinking is not lost; none of it is decided.

**On "a new project must promote creativity."**
- Tidying and creativity pull opposite ways. Talking opens an idea up; sorting it under headings closes it down. So the page puts talking first and tidying last, and tidying is never automatic.
- The most useful part of the tidy version may be its last heading, "Not said yet". It shows the gaps without filling them, and the crew's tiles then fill them with choices. That is the creative loop: say it loosely, see what is missing, pick.
- The riskiest assumption is that a blank page with better tools is where creativity starts. Most makers start from something they saw. Other ways in, not built:
  - **Start from a community project:** "like this one, but…" The Git model already supports it: a remix is a branch.
  - **Start from the attachment:** paste a video and nothing else, and the crew asks what about it you want.
  - **Three sketches:** before any question, the crew shows three different takes on the idea as pictures, and the user picks a direction.
  - **Constraints as prompts:** "what if it had no screen", "what if it ran a year on one battery" as tiles the user can flip.
  - **Take away the text box:** build the brief entirely from tiles, for the user with no hardware background.
- The cheapest test: watch three people write a brief with and without Talk it through, and count how many attach something.

**On the community criteria.**
- "Proof that it works" is, today, the maker's word plus files. What no other site has is the meter readings: Gadget Forge knows what each test step should read. A listing whose readings match the design is measured proof, and that is the thing to lead with.
- The stronger proof is a second build. "Built by 3 people" on a card says more than any video. A build by someone else should be its own small submission (photos and readings) attached to the project.
- A count of photos invites three photos of anything. Named shots (the whole thing, the wiring, in use) are asked for but not checked.
- Who hates this: the maker with a great design and no time to film. Consider two shelves, "Designed" and "Built", so unbuilt designs can still be seen without diluting the word community.

**On where the community lives.**
- The idea store is already a Git repository with a folder per idea per user. A public repository of ideas could be the community: a listing is a pull request, the gates run as its checks, a star is a star. No server to build, and it fits "version control for hardware" and the open-data decision.

**Questions only Nikhil can answer.**
1. May the crew read the one folder the brief's pictures are saved in? Today it can read no files at all, so it cannot see pictures.
2. Is the community a public Git repository, or a hosted service?
3. Will Gadget Forge ever be charged for? If yes, SponsorBlock, Reddit and YouTube reading each need a different answer.

## UI sweep (2026-11-30, branch `ui-sweep`)

Nikhil's four points and what changed:

| Point | Change |
|---|---|
| A card's pictures were hard to step through | Arrows on every card with more than one picture, a "2 of 3" count, swipe, and arrow keys on a focused card. Only that card's media is redrawn. The build leads: the video first, then photos of the build, then pictures of the design. |
| A card must take one short video | One video per project, 10 seconds or less, MP4 or MOV. The length is read from the file on the server (`forge/media.py`, no install) and checked in the browser before uploading. The video plays muted and looped on the card, or with controls when the person has reduced motion on. |
| Banner and title said the same thing | The home page keeps its big heading and has no visible bar: the account circle sits on the page and floats over the cards once the list scrolls. Every other screen shows the name in its bar. |
| The account page did not match | Same bar (name, page name, account circle, shown as current), same width, same wording; its second title is gone. |
| Project titles were too long | A gadget has a name of 1 to 3 words, at most 24 characters: Steve gives it in the spec and the spec gate checks it. A project without one is named from the first words of the idea. The full idea stays on the card and as the title's tooltip. |

Found in the sweep and fixed:

- Three different costs ($32.90 on the card, $0.50 on the stage, a "To buy" that included parts already owned) now each say what they are: "total" on the card, "to buy" on the stage, and both lines in the parts list.
- Stored gate results read "1 checks", "1 requirements", "piece(s)", and "waiting for the user to choose" after the choice was made. Read back correctly now.
- The stage's "Home" button reset the camera, not the page: renamed "Reset view". On a phone the stage buttons are icons with labels for screen readers.
- On a phone the gate pills overflowed the bar; the bar now keeps the name and the panel lists the gates.
- "Share" showed on projects not yet designed; it now shows only on finished ones.
- Labels in capitals (PROOF, NEW IDEA) are sentence case. Figures use the body face with even digits, not the code face.
- One spelling, GadgetForge, in every bar and page title.
- Keyboard focus is visible everywhere; animations stop for people who turn motion off.
- Videos are served so Safari can play them (range requests).

Not checked: on a real phone and in Safari; with real build photos; with many cards.
