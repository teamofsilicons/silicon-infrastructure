# Bringing a project up to date

For whoever works on a Team of Silicons project, a person or an agent. The core apps (Accounts, Apps, Developers, Interfaces, Organizations, Contacts,
Ting, Payments, Stream) were changed in December 2026. This is what the other projects need too, and why.

**These are rules and questions, not a patch.** Projects are built differently. Keep what works, and change what breaks a rule. For each part:

- **Rule**: the same everywhere. If your project can't follow it, write down why and ask.
- **Check**: how you find out whether your project follows it.
- **May differ**: what you decide yourself. Don't rebuild a working service to look like another one.

This guide grows with every release. What each one taught is at the end.

## 1. First, find out what is true

Read the code that runs, not the documents. Change nothing yet.

- **What is live?** `main` and the image in the cluster. The last commit on `staging` may never have run.
- **Was your project hit by the change of 27 and 28 December?** A search-and-replace removed `/v1` in about 25 repositories, in some places and not in others. Signs: routes without
  `/v1` on the backend, a page that forwards `/api/v1`, numbers inside the answer of `/health`, and a `staging` that fails since then. Compare with the last commit before it, and take
  back only that change. Commits of other people from those days may be good.
- **Who calls you, and whom do you call?** Other apps, installed programs, webhooks, scheduled jobs. Look for addresses in the code, in settings and in saved files.
- **What do installed programs use?** A program on somebody's computer keeps the address that was built into it or that it once saved. Look at the published versions, not at the newest code,
  and run an old one against the real address.
- **Is a failing test right?** Some were outdated, some had never run, and some had found a real fault. Find out which before you change either side.

## 2. The website and the backend are separate

**Rule**
- Pages: `https://<app>.teamofsilicons.com`. API: `https://backend.<app>.teamofsilicons.com/v1/…`. The version stays in the address.
- A website never routes, rewrites or passes a request on to its backend. The browser calls the backend itself. A page may *redirect* a browser.
- Where a sign-in returns to on the page's address, that page only redirects to the backend, which ends the sign-in.

**Check**
- Search the website for rewrites, `fetch` to the backend inside server code, API routes, and secrets. A website needs no secret.
- The backend allows exactly the page's origin (CORS) for requests with a cookie, and any origin only for requests with a bearer token.
- The sign-in cookie belongs to the backend's host and is `HttpOnly`, `Secure` and `SameSite`. A request that changes something with a cookie checks where it came from.
- `https://<app>…/v1/health` doesn't answer JSON from the backend.
- **Who else sends something to the page's address?** Payment providers, sign-in providers, webhooks of other apps, installed programs. What the page used to pass on stops arriving, and the sender rarely complains.
  Look at the setting in the provider's own dashboard, not only in your documents.

**May differ:** the framework, whether there is a website at all, and what it renders on the server without the backend.

## 3. The API

**Rule**
- One address for one thing, under `/v1`. Until the launch we may break it. **After the launch, never:** add, don't change or remove.
- `/healthz` and `/health` answer a plain "ok". `/readyz` says whether it can work. None of them shows counts, sizes, versions of parts, or addresses.
- Every error has the same shape: a `code` for programs, a `message` for people, and a `hint` that says what to do next.
- Answers carry only what the caller may see and needs. A public answer gets its own list of fields.
- A call that creates something or moves money takes an idempotency key, kept per account, so a repeated call does it once.
- Lists have pages. Requests, bodies and waiting times have limits.
- Key your data on an account's `uuid`. Ids and names change.

**Check**
- Call every route in the API description, and look for routes that are missing there. A test should do this.
- Say what happens when an optional field is left out. If the guess could cost somebody money or data, make the field required.
- Look for two names of the same thing, retired addresses, and commands that call them. Remove them before the launch.

**May differ:** REST, MCP, WebSocket or a stream. What matters is one contract, written down and tested.

## 4. Sign-in and tokens

**Rule**
- Don't ask Accounts about the same token on every request. Check it yourself, remember the answer, and let Accounts tell you about sign-outs.
- A sign-out may take a few minutes to arrive everywhere. **Before anything that can't be undone, such as moving money, always ask live.**
- If Accounts can't be reached, answer 503. Never treat an unknown token as a good one.

**Check**
- Rust: use `TokenChecker` from `silicon-accounts-client` 0.11 or newer: `check` for normal requests, `check_live` for the others. Other languages: the five rules in "Hear about sign-outs" in the
  Accounts API reference. Follow all five; the short version is wrong after a broken connection.
- Count the questions to Accounts before and after. Ting went from 62 to 2 for one open connection of 31 minutes.
- Don't log tokens, codes or secrets, and don't put them in an address.

**May differ:** if your answer depends on more than the token, for example on rights in an organization, asking every time can be right.

## 5. Events instead of asking again and again

**Rule**
- When another service must learn about a change, tell it. It says when it has it. What wasn't confirmed is kept and sent again when it is back.
- Use this where it clearly saves work. A cheap question every few minutes may stay.

**A design that works** (Accounts: `GET /v1/events/stream` and `POST /v1/events/ack`; in Rust, `EventReceiver`)
1. Write the event in the same database transaction as the change. A change without its event, or the other way round, can then not happen.
2. Every event has a number that only grows. The receiver says "I have everything up to this one", by a name you remember.
3. Push over one long connection that the *receiver* opens. It needs no public address and no key of its own.
4. After a break, first send what wasn't confirmed, then say "ready", then go on. Send again after 10 seconds, then ever more slowly.
5. A heartbeat shows that the connection lives. Say why you close one, and tell a receiver that was away too long to read everything anew.
6. An event can arrive twice. The receiver saves its number together with its own change, and skips a number it has.
7. Copies that share a database share one name. Copies that remember things in memory each need a name of their own.

**What it saves:** Organizations asked Accounts for news 30 times a minute, day and night. Since it is told, it asks zero times and hears of a change at once.

**Check**
- Search for timers, `sleep` in loops, "last updated" questions and `setInterval`. For each: who needs the answer, how fast, and what does it cost per day?
- Stop the receiver, change something, start it again: did the event arrive? Do the same with the sender.
- Inside one service, Postgres `LISTEN`/`NOTIFY` can wake a worker. It isn't kept, so the table stays the truth, and the worker looks into it when it starts and after a break.

**May differ:** the transport. Webhooks are right for receivers with a public address, a WebSocket for something that is one already. For messages to Silicons, use Ting.

## 6. Going live

**Rule**
- Merge into `staging`: everything is tested and the image is stored. Nothing goes live.
- Merge `staging` into `main`: that image goes live, the website follows when the new copies are ready, and both are watched for 15 minutes and go back together if the server fails.
- `main` takes only a commit whose tests on `staging` all passed. Only the people who may release can merge there. Everybody on the team can merge into `staging`.

**Check**
- [DEPLOYS.md](DEPLOYS.md) says what to add. Copy [backend.example.yml](deploys/backend.example.yml), and keep what your project has besides.
- `python deploys/check_callers.py` in your project, before the first merge to `main`: GitHub refuses a whole run without a word when it gives too few rights.
- **All** tests run on a push to `staging`, without path filters. A test that didn't run can't fail.
- A test of a page or a program needs a machine GitHub has. ARM Macs are often missing: use them only for what depends on them, and start the job again when it got none.
- Vercel: production branch `website`, new builds get the domain by themselves, no previews. The branch must exist and stand at the commit that is live, before the first release.
- Set `SILICON_DEPLOYS` to `images` until you want to go live, then to `on`.
- **Can the cluster report to GitHub?** `kubectl -n argocd get deployment argocd-notifications-controller` must show one ready copy. Without it every release goes back after an hour, however well it runs
  (DEPLOYS.md, "Keys").
- Follow your first release to its end, step by step, in the run *and* in the cluster. Look at who wrote the mark `silicon/production` on the commit: it must be the cluster's App (`silicon-infrastructure-cluster[bot]`), not a person. A new project's repository must first be added to that App ([DEPLOYS.md](DEPLOYS.md), "Keys").

**May differ:** no website, more than one program, no program for people's computers. Leave those parts out.

## 7. The server itself

**Rule**
- The old and the new version run side by side for a while, and the old one may come back. So the new database must still work for the old version. Remove a column one release after nothing uses it.
- The new server must work with the pages of the release before.
- When it stops, it finishes what it has. That includes connections the system has made but the program hasn't accepted yet, and those whose first request is on its way.
- What nobody needs any more goes completely: deleting an account also deletes what hangs on it.

**Check**
- Run two copies, send requests all the time, stop one: not a single request may fail. Stream lost 1 of 7,543 this way, and it was a real fault.
- Quiet connections stay open longer than the load balancer keeps them (900 seconds), or are closed right after each answer. See [CONTRACT.md](CONTRACT.md).
- If your program ends TLS or QUIC itself, let it prefer the hybrid post-quantum key exchange (X25519MLKEM768). Behind our load balancer this is done.
- Does it record anything about people that it doesn't need? Accounts records no telemetry, and the privacy page says so.

**May differ:** everything else inside it. An efficient service that is built differently is fine.

## 8. Documents

**Rule:** a change and its documents are one pull request. Whoever reads only the documents must be able to use the service.

**Check**
- Addresses, field names, limits, error codes and examples match the code. Try the examples.
- The API description comes from the code or is tested against it, its version included.
- Also `README.md`, the pages on the developer site, `llms` files, the help texts of programs, the privacy page, and the guide for going live.
- Old records of what was tested keep their date and stay as they are.

## 9. Ask first

Stop and ask the owner before you:
- release, or change who may release
- turn off or weaken a protection
- create, change or publish a key or a password
- delete data, a database column, a project or a branch that isn't yours
- break something that installed programs or other apps use
- change what money does, what is public, or what the privacy page promises

## 10. Done means

- [ ] What is live, who calls it and what was broken is written in the pull request
- [ ] Page and backend are separate, and the page passes nothing on
- [ ] Every route is in the description and tested, and errors have one shape
- [ ] Tokens are checked here, sign-outs arrive, and money asks live
- [ ] No question is asked again and again where an event would do, or the reason is written down
- [ ] All tests run on `staging` and pass, and `check_callers.py` finds nothing
- [ ] A copy can stop under load without losing a request
- [ ] The version before works with the new database
- [ ] The documents match, and somebody tried their examples
- [ ] After the release: page, API, sign-in and the installed program were tried on the real addresses. `node scripts/look.mjs FOLDER https://<app>.teamofsilicons.com/` opens the page in a real browser and lists what
      fails; with `--press "Log in"` it follows the sign-in, and nobody has to sign in for it

## 11. What the releases taught

| Date | What happened | What to check in your project |
|---|---|---|
| 29 Dec 2026 | A workflow gave too few rights. GitHub started nothing and showed no log | Section 6, `check_callers.py` |
| 29 Dec 2026 | The step that finds the tested commit refused every merge to `main`. No test had ever run that step | Run the shell steps of your workflows on real input, not only the programs they call |
| 29 Dec 2026 | One project's website tests could never start on GitHub: its lock file had no parts for Linux | Your lock file has the optional parts for every system you build on |
| 29 Dec 2026 | A stand-in for Accounts named personal accounts in its events. The real one never does | Compare your stand-ins with the real answers |
| 29 Dec 2026 | A stopping copy reset connections it hadn't accepted yet | Section 7, two copies under load |
| 29 Dec 2026 | GitHub had no free ARM Mac for almost half of the jobs | Section 6 |
| 29 Dec 2026 | Installed programs had saved an old address. The newest version translates it, older ones can't update themselves | Section 1, the address your published program uses |
| 29 Dec 2026 | The Accounts program up to 0.8.1 has the page's address built in. It stopped working as announced, but it only says "not allowed", and nobody learns from it that an update helps | Section 1. Publish the new program first, and let the old address answer "please update" in the shape of your errors |
| 29 Dec 2026 | Before Payments' page stopped passing requests on, somebody had to know where the payment provider sends its messages. It was the backend's address already | Section 2, who else sends something to the page |
| 29 Dec 2026 | Two websites were live, but the release waited in vain to hear of it: their Vercel projects write no deployment entry on GitHub, only a mark on the commit. It would have put the old website back | Nothing to do any more, the release reads both. Still, follow your first release until *every* job has ended, not only until the page looks right |
| 29 Dec 2026 | A required check was skipped for changes that touch only documents. Such a change could never be merged | A check that `staging` or `main` requires runs for every change, without path filters |
| 29 Dec 2026 | A second website of the same repository was linked to Vercel while the first one was being built. The mark `Vercel` then stayed at "pending" for ever, although both builds had finished | Link every website before the commit that you want to release gets built on `staging` |
| 29 Dec 2026 | Services took "this sign-in has ended" for "this person may no longer see it" and deleted what they kept for that person | A 401 means: sign in again. Only a 403, a 404 or an event takes access away. Keep unsaved work until then |
| 29 Dec 2026 | A worker that now sleeps instead of asking every second missed work that became due later | Section 5. A sleeping worker needs both: a wake-up when something is written, and the time when the next thing is due. Read that time again after every round |
| 29 Dec 2026 | A server refused an upload that was too large and closed the connection at once. Some programs then saw a broken connection instead of the reason | Read on for a few seconds and megabytes after refusing, then close |
| 29 Dec 2026 | A list of suggestions closed when the mouse button went down. The button below it moved, and the click missed it | Let what is under the pointer move only after the button is up again |
| 29 Dec 2026 | Browser tests looked for words of the sign-in page that had changed | Look for roles and stable marks, not for sentences of another project's page |
| 29 Dec 2026 | A test compared the number of its checks with a number written down. A new check made it fail, a missing one would have too, but nobody knew which | Name what is missing or new instead of only counting |
| 29 Dec 2026 | The cluster's reporter had never run, because its key didn't exist. Releases looked automatic, but a person had written the green marks. The App exists since 30 Dec 2026 | Section 6, who writes the mark |
| 30 Dec 2026 | The published `ting` program still called an address that had stopped answering, and nobody noticed for days: its version number was the same as in the code, so it looked up to date | Compare the code since the last publication, not the version numbers. Then start the *published* program once: `PROGRAM accounts --json` names the address, and that address has to answer |
| 30 Dec 2026 | A program's code had changed several times since it was published, but its version hadn't. Nothing asked for a new release | `deploy/packages.toml` makes `staging` ask for a new version and notes whenever the program's code changes |
| 30 Dec 2026 | A server answered a computer as if its owner had allowed nothing, because it hadn't loaded the answer yet. The app believed it and deleted what the owner had allowed | "I don't know yet" and "nothing" are different answers. An app deletes only after a clear no |
| 30 Dec 2026 | The second workspace of a repository had a lock file of its own. The new version was missing in it, and only the release build noticed | Build with `--locked` in every folder that has a lock file, before the tag |
| 30 Dec 2026 | Two test programs ran side by side and took the same UDP port. Each passed alone | Give every test lane its own ports, and ask the system for a free one where you can |
| 30 Dec 2026 | One system's picture library allowed one pixel more than the format's usual reader. The file opened nowhere else | Set the limit in your own code when different systems use different libraries |
| 30 Dec 2026 | GitHub answered 404 for a run that had just started | Ask again for a minute before you call it a failure |
