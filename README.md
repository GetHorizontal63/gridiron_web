<p align="center">
  <img src="web/assets/logos/gridiron.png" width="96" alt="Gridiron logo">
</p>

<h1 align="center">Gridiron</h1>

<p align="center"><b>Fantasy football you host yourself: draft, lineups, live scoring, trades, waivers and playoffs, on your own server.</b></p>

<p align="center"><img src="docs/img/hero.png" alt="The My Team page in Gridiron: the team header, the live matchup against this week's opponent and the week's lineup"></p>

<p align="center"><i>My Team on the website: this week's matchup, live score and lineup.</i></p>

Gridiron runs on your own machine: a NAS, a home server, or anything else that runs Docker. Your league plays on it the
way it would on ESPN or Sleeper, and the league's data stays on that machine. Live NFL scores and stats come from
ESPN's free public game data, so nobody needs an ESPN account.

You set everything up in the browser. You create the admin account, then either start a new league or import one from
ESPN with its whole history. Then you set the league's name and logo and invite your managers. Managers can use the
website or the Gridiron phone app.

| What | Where |
|---|---|
| Server and website (this repository) | **https://github.com/GetHorizontal63/gridiron_web** |
| Android app | **https://github.com/GetHorizontal63/gridiron_android** |

---

## Contents

| | |
|---|---|
| [Quick start](#quick-start) | Get a league running in three commands |
| [What you need](#what-you-need) | The machine, the network, and the settings file |
| [The site at a glance](#screen) | What each part of the main page does |
| [Install](#install) | Docker Compose, TrueNAS SCALE, or a cloud server with HTTPS |
| [Set up your league](#setup) | The three setup steps, with pictures |
| [Manage League](#manage) | Every commissioner setting, tab by tab |
| [The draft room](#draft) | Running the draft, and what managers see |
| [The player card](#player-card) | Profile, charts, and how a player compares with the field |
| [Game day](#game-day) | Live scoring, matchups and lineup locks |
| [The phone app](#phone) | Gridiron for Android |
| [Troubleshooting](#troubleshooting) | Fixes for common problems, step by step |
| [Reference](#reference) | Settings, backups, security, command line, how it works |

---

<a id="quick-start"></a>

## Quick start

| 1. Download | 2. Configure and start | 3. Open the site |
|---|---|---|
| `git clone https://github.com/GetHorizontal63/gridiron_web.git gridiron`<br>`cd gridiron` | `cp gridiron.env.example gridiron.env`<br>`docker compose --env-file gridiron.env up -d --build` | Go to **http://&lt;the machine's address&gt;:8080**.<br>A new install opens **Setup**. |

> [!IMPORTANT]
> Everything your league has is stored in one folder, `GRIDIRON_DATA` (by default `./data`, next to the code). **Back it up.**
> Before managers sign in from outside your home network, put the site behind HTTPS and set
> `GRIDIRON_COOKIE_SECURE=1` (see [Security](#security)).

---

<a id="what-you-need"></a>

## What you need

- **A machine that runs Docker:** Linux, macOS, Windows, a NAS such as TrueNAS SCALE, or a rented cloud server
  ([Option C](#option-c-a-cloud-server)).
- **Git**, to download the code and update it later. You can also use **Code → Download ZIP** on GitHub.
- **Disk space:** about 300 MB for the app, plus a little for each season your league plays.
- **An internet connection** on that machine. Live scores, the NFL player pool and team rosters come from ESPN and
  Sleeper.
- **A way for your managers to reach the machine.** Any one of these works:
  - your home network;
  - a VPN such as Tailscale;
  - a tunnel or reverse proxy that gives you an HTTPS address.

**The settings most installs change.** All of them are in `gridiron.env`; [Settings](#settings) has the full list.

| Setting | Default | Change it when |
|---|---|---|
| `GRIDIRON_DATA` | `./data` | You want the league stored somewhere else, such as a NAS dataset you snapshot |
| `GRIDIRON_PORT` | `8080` | Something else already uses port 8080 |
| `GRIDIRON_TZ` | `America/New_York` | Your league runs in another timezone. Lineup locks and waiver runs follow it. |
| `GRIDIRON_COOKIE_SECURE` | `0` | The site is served over HTTPS: set it to `1` |
| `GRIDIRON_ALLOWED_ORIGINS` | empty | Managers use an HTTPS address such as `https://league.example.com` |

League settings are **not** in this file. Teams, scoring, the schedule, playoffs and trade rules are set by the
commissioner in the app, under [Manage League](#manage).

---

<a id="screen"></a>

## The site at a glance

<img src="docs/img/tour.png" alt="The My Team page with numbered callouts on the navigation, team header, lineup and toolbar">

| # | What it is | What it does |
|:-:|---|---|
| 1 | **My Team** | Your team: lineup, matchup, players, draft and league pages. Managers spend most of their time here. |
| 2 | **Manage League** | League settings. Only the commissioner can change them (see [Manage League](#manage)). |
| 3 | **League menu** | Roster, Matchup, Players, Draft, League, Scoreboard, Standings, Schedule, Playoffs, Trades, Activity. |
| 4 | **Team header** | Your team's name, manager, record, place in the division, and points for and against. |
| 5 | **Team tabs** | Lineup, Chat, Achievements, News, Waivers, Trade Offers, and Edit Team (name, abbreviation and logo). |
| 6 | **Open the matchup** | The week's head-to-head view, with live scores and win chance. |
| 7 | **Lineup** | This week's starters and bench, with each player's game, FP+, boom and bust rate, rank, average, projection and points. Click a player for their [player card](#player-card). |
| 8 | **Dark mode** | Switches the whole site between light and dark. |
| 9 | **Notifications** | Trade offers and answers, trades going through, and waiver results. |

The top menu also has **Stats**, **Managers**, **Players**, **Recordbook** and **Past Seasons**. These are the league's
history pages: standings, records, player and manager pages, and analytics. They build up week by week as the league
plays, and anyone can read them without signing in, like a league website.

<table><tr>
<td width="50%"><img src="docs/img/standings.png" alt="The Standings page, with one table per division"></td>
<td width="50%"><img src="docs/img/players.png" alt="The Players page: search, position filters, and a table of players with FP+, boom, bust, rank and points"></td>
</tr><tr>
<td align="center"><sub><b>Standings:</b> one table per division</sub></td>
<td align="center"><sub><b>Players:</b> available players, free agents and waivers, with the same stats as the lineup</sub></td>
</tr></table>

---

<a id="install"></a>

## Install

### Option A: Docker Compose

1. Download the code onto the machine:
   ```bash
   git clone https://github.com/GetHorizontal63/gridiron_web.git gridiron
   cd gridiron
   ```
2. Make your settings file:
   ```bash
   cp gridiron.env.example gridiron.env
   ```
   Open `gridiron.env` and set at least `GRIDIRON_DATA`, the folder where the league is stored. Change
   `GRIDIRON_PORT` and `GRIDIRON_TZ` if you need to.
3. Start it:
   ```bash
   docker compose --env-file gridiron.env up -d --build
   ```
4. Open `http://<the machine's address>:<GRIDIRON_PORT>`. It takes you to [Setup](#setup).

**To update**, run these in the same folder. Your league data in `GRIDIRON_DATA` is not touched:
```bash
git pull
docker compose --env-file gridiron.env up -d --build
```
The database upgrades itself when the new version starts.

### Option B: TrueNAS SCALE

1. Make a dataset for the app, for example `tank/apps/gridiron`. Put two folders in it:
   - **`app`**, holding this repository. From the TrueNAS shell, run
     `git clone https://github.com/GetHorizontal63/gridiron_web.git /mnt/POOL/apps/gridiron/app`.
     The folder must contain `server/` and `web/`.
   - **`data`**, empty. The league is stored here.
2. Open `truenas.yaml` and replace `/mnt/POOL/apps/gridiron` with your dataset's path. It appears in two places.
   Change the port if 8080 is taken.
3. In TrueNAS go to **Apps → Discover Apps → ⋮ → Install via YAML** and paste the file.
4. Open `http://<your NAS's address>:8080`. It takes you to [Setup](#setup).

**To update**, run `git -C /mnt/POOL/apps/gridiron/app pull`, then restart the app. The `data` folder is not touched.
Snapshot the dataset first if you want a way back.

### Option C: A cloud server

A small rented server gives the league a public HTTPS address that works from anywhere. It costs about $5 to $12 a
month. You also need a domain name (bought from any registrar) whose DNS settings you can change.

Steps 1 to 3 happen on your own everyday computer: a terminal and a web browser. From step 4 on you type into the
same terminal, but after `ssh` the commands run on the cloud server.

**1. Make an SSH key on your own computer** (once; it is how you sign in to the server, instead of a password).

| On | Run | Then copy the key with |
|---|---|---|
| Windows (PowerShell) | `ssh-keygen -t ed25519` and press Enter at each question | `Get-Content $env:USERPROFILE\.ssh\id_ed25519.pub \| Set-Clipboard` |
| macOS | `ssh-keygen -t ed25519` and press Enter at each question | `pbcopy < ~/.ssh/id_ed25519.pub` |
| Linux | `ssh-keygen -t ed25519` and press Enter at each question | `cat ~/.ssh/id_ed25519.pub`, then select and copy the line |

If `ssh-keygen` says the file already exists, answer `n` and use the key you have.

**2. Rent the server.** Pick one provider. All three are reliable: Hetzner is cheapest, DigitalOcean is simplest,
and Hostinger is handy if your domain is already there.

<details open>
<summary><b>DigitalOcean</b></summary>

1. Sign up at **https://www.digitalocean.com** and add a payment method.
2. In the control panel, click **Create** (top right) → **Droplets**.
3. **Choose Region:** the one nearest your league, for example **New York**.
4. **Choose an image:** **OS** → **Ubuntu** → version **24.04 (LTS) x64**.
5. **Choose Size:** **Basic** → **Regular** → the **2 GB / 1 CPU** plan.
6. **Choose Authentication Method:** **SSH Key** → **New SSH Key**. Paste the key you copied in step 1, name it,
   and click **Add SSH Key**.
7. Optional: tick **Enable automated backup plan** (a little extra a month; it backs up the whole server).
8. **Hostname:** `gridiron`. Click **Create Droplet**.
9. When it shows as running (about a minute), copy its **ipv4** address from the Droplets list.

</details>

<details>
<summary><b>Hetzner Cloud</b></summary>

1. Sign up at **https://www.hetzner.com/cloud** and verify your account (Hetzner may ask for ID or a payment check
   first; this can take a few hours).
2. In the **Cloud Console**, open your project (or create one called `Gridiron`) and add a server
   (**Add Server**, or **Create Resource** → **Servers**).
3. **Location:** the one nearest your league, for example **Ashburn, VA** (US East) or **Hillsboro, OR** (US West).
4. **Image:** **Ubuntu 24.04**.
5. **Type:** **Shared vCPU** → **x86** → **CPX11** (2 vCPU, 2 GB RAM).
6. **Networking:** keep **Public IPv4** on.
7. **SSH keys:** **Add SSH key**, paste the key you copied in step 1, name it, and click **Add SSH key**.
8. Optional: tick **Backups** (it backs up the whole server).
9. **Name:** `gridiron`. Click **Create & Buy now**.
10. When it shows as running, copy its **IPv4** address from the server list.

</details>

<details>
<summary><b>Hostinger</b></summary>

Gridiron needs a **VPS** plan. Hostinger's web hosting plans (Single, Premium, Business) can't run it.

1. Sign in at **https://hpanel.hostinger.com** (or sign up), go to **VPS** and buy a **KVM 1** plan (KVM 2 if you
   want more room).
2. The setup that follows asks a few questions:
   - **Location:** the one nearest your league, for example the United States.
   - **Operating system:** plain **Ubuntu 24.04**, with no control panel or app template.
   - **Root password:** set a strong one and keep it in your password manager.
   - **Additional features:** tick **Daily auto-backups** (paid; it backs up the whole server). Leave **Docker
     manager** off, because step 5 installs Docker. **Monarx malware scanner** is for PHP and WordPress sites and can
     stay off.
3. Wait until the VPS list in hPanel shows it as **Running**, and copy its **IP address** from that list.
4. Put your SSH key on the server, from your own computer. It asks you to type `yes` to trust the server, then for
   the root password (the last time you need it):
   - Windows (PowerShell):
     ```powershell
     Get-Content $env:USERPROFILE\.ssh\id_ed25519.pub | ssh root@SERVER_IP "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
     ```
   - macOS or Linux: `ssh-copy-id root@SERVER_IP`

   Check it with `ssh root@SERVER_IP`: it should sign you in without asking for a password. Type `exit` to leave.

</details>

**3. Point your domain at the server.** Sign in where you bought the domain, open its DNS settings, and add one
record. Leave every other record alone.

| Type | Name (Host) | Value (Points to) | TTL |
|---|---|---|---|
| A | `league` | the server's IPv4 address | Automatic, or 300 |

If your domain's DNS is on Cloudflare, set the record's **Proxy status** to **DNS only** (grey cloud), or the HTTPS
certificate in step 8 can't be issued.

The league then lives at `league.example.com` (with your domain). The record can take from a few minutes to a few
hours to reach everyone. Check it with `nslookup league.example.com`: when it prints the server's address, go on.

**4. Sign in to the server from your computer** (`ssh`), then add a firewall and automatic security updates. Everything
from here on runs on the server; type `exit` to leave it.
   ```bash
   ssh root@league.example.com
   apt update && apt -y upgrade
   ufw allow OpenSSH && ufw allow 80 && ufw allow 443 && ufw --force enable
   apt -y install unattended-upgrades
   ```
**5. Install Docker, then the code and a data folder:**
   ```bash
   curl -fsSL https://get.docker.com | sh
   mkdir -p /srv/gridiron/data && chown 568:568 /srv/gridiron/data     # the container runs as uid 568
   git clone https://github.com/GetHorizontal63/gridiron_web.git /srv/gridiron/app
   cd /srv/gridiron/app && cp gridiron.env.example gridiron.env
   ```
**6. In `gridiron.env`, set:**
   ```ini
   GRIDIRON_DATA=/srv/gridiron/data
   GRIDIRON_PORT=127.0.0.1:8080
   GRIDIRON_TZ=America/New_York
   GRIDIRON_COOKIE_SECURE=1
   ```
   `127.0.0.1:8080` matters. Docker opens published ports straight through the firewall, so without it the site
   would also be reachable over plain HTTP. With it, only the HTTPS proxy in step 8 can reach Gridiron.
**7. Start it:** `docker compose --env-file gridiron.env up -d --build`. Then `curl http://127.0.0.1:8080/api/health`
should print `{"ok":true}`.
**8. Add HTTPS with Caddy**, which gets and renews the certificate by itself:
   ```bash
   apt -y install caddy
   printf 'league.example.com {\n    encode gzip\n    reverse_proxy 127.0.0.1:8080\n}\n' > /etc/caddy/Caddyfile
   systemctl reload caddy
   ```
**9. Open `https://league.example.com`.** It takes you to [Setup](#setup).

The phone app connects to `league.example.com` with no extra settings. If another website of yours signs managers
in to this server, add its address to `GRIDIRON_ALLOWED_ORIGINS`. To update, use the same commands as Option A,
in `/srv/gridiron/app`. Back up `/srv/gridiron/data` (see [Backups](#backups)), or turn on your provider's snapshots.

---

<a id="setup"></a>

## Set up your league

A new install opens **Setup**. It has three steps.

### Step 1: Your account

<table><tr>
<td width="420"><img src="docs/img/setup-1.png" width="400" alt="Setup step 1: league name, your name, email and password"></td>
<td>

1. **League name.** It is shown at the top of every page. It defaults to **Gridiron Fantasy Football**. You can
   change it here, or later in **Manage League → League & logo**.
2. **Your name** and **email.** You sign in with the email.
3. **Password**, at least 10 characters, typed twice.
4. Press **Create account**.

You become the site admin and your league's commissioner.

</td></tr></table>

### Step 2: Your league

<img src="docs/img/setup-2.png" width="560" alt="Setup step 2: Start a new league, or Import from ESPN">

Choose how the league starts.

<table><tr>
<td width="420"><img src="docs/img/setup-new.png" width="400" alt="A new league: name, season, teams, divisions, regular season weeks and playoff teams per division"></td>
<td>

**Start a new league**

1. Check the **league name** and **season**.
2. Set the number of **teams** and **divisions**. Each division needs an even number of teams.
3. Set the **regular season weeks** and the **playoff teams per division**.
4. Leave **Show this league on the site's public pages** ticked, or untick it for a test league.
5. Press **Create league**.

You get team 1. The schedule is built straight away, and the NFL player pool loads within a minute.

</td></tr><tr>
<td width="420"><img src="docs/img/setup-espn.png" width="400" alt="Import from ESPN: league ID, first and last season, and the two cookies for private leagues"></td>
<td>

**Import from ESPN**

1. Enter the **ESPN league ID**. It is the number after `leagueId=` in your ESPN league's address.
2. Enter the **first season** and **last season** to import.
3. **Private leagues only:** also paste your `espn_s2` and `SWID` cookies. To find them, sign in at espn.com, open
   your browser's developer tools, and go to **Application** (or **Storage**) **→ Cookies → espn.com**. They are sent
   to ESPN for this import only and never saved.
4. Press **Import from ESPN**.

**What comes in:** every season's results, rosters week by week, drafts, divisions, standings and records.

**Then:** choose the season to play here and which team is yours. If ESPN already has that season's rosters, they
come over with ESPN's real schedule and your league's scoring. If not, the season starts ready for a draft.

</td></tr></table>

### Step 3: Invite your managers

<table><tr>
<td width="420"><img src="docs/img/setup-invites.png" width="400" alt="Invite links, one per team"></td>
<td>

Each team gets a one-time invite link.

1. Send each manager their link, by text, by email or in the group chat.
2. The manager opens it, makes an account, and claims their team.
3. Each link works once and expires after `GRIDIRON_INVITE_DAYS` days (14 by default). You can make new ones in
   **Manage League → Teams & invites**.

Next, check the settings in [Manage League](#manage), then set up the [draft](#draft).

</td></tr></table>

> [!TIP]
> Don't make accounts for your managers yourself. Send them the invite links, so each manager signs up with their own
> email and password.

---

<a id="manage"></a>

## Manage League

**Manage League** holds every league setting. Managers can read most of it; only the commissioner can change it.

### Scoring

<img src="docs/img/comm-scoring.png" alt="The Scoring tab: Save changes, then one table of rules per group: passing, rushing, receiving, kicking, punting">

1. Change the points for any rule. The rules are grouped: **Passing**, **Rushing**, **Receiving**, **Kicking**,
   **Punting**, **Team defense / special teams**, **Head coach** and **Other**.
2. In **Save changes**, choose the week the change **takes effect in**. Add a note if you like; managers see it.
3. Press **Save scoring changes**.

Weeks that have already started keep the rules they were played under. A change made for a later week is listed
under **Scheduled changes**, where you can edit or cancel it. **Change history** lists who changed what, and when.

Rules marked **approximate** are worked out from ESPN's play-by-play rather than read from a box score.

<table><tr>
<td width="420"><img src="docs/img/comm-penalties.png" width="400" alt="Penalty and Penalty Yards rules for team defense and for players, with -0.1 points per yard"></td>
<td>

**Penalties**

Gridiron reads every accepted penalty in ESPN's play-by-play. It charges each one to the player it was called on, or
to the team's defense / special teams.

| Rule | What it counts |
|---|---|
| **Other → Penalty** | Each accepted penalty called on the player |
| **Other → Penalty Yards** | Points per yard of those penalties |
| **Team defense / special teams → Penalty** | Each accepted penalty on the defense or special teams |
| **Team defense / special teams → Penalty Yards** | Points per yard of those penalties |

All four start at **0**. If you set **Penalty Yards** to `-0.1`, a 10-yard holding call costs a running back one
point. Declined and offsetting penalties don't count.

</td></tr></table>

### Roster & lineup

<img src="docs/img/comm-roster.png" alt="Lineup slots per team, the FLEX eligible positions, and position limits">

1. **Lineup slots per team:** how many of each slot every team starts, plus bench and injured reserve. Punter and
   head coach slots are available too.
2. **FLEX eligible positions:** tick the positions that may play the FLEX slot. The default is RB, WR and TE.
   Everywhere in the app, the slot is then labelled with your choice, for example **Flex (RB/WR/TE)**.
3. Tick **If a team would have too many players, move extras to the bench** when you reduce a slot. Without it, the
   save is refused while a team still has a player in a slot that would disappear, or in a FLEX slot his position can
   no longer play.
4. Press **Save slots**.
5. **Position limits:** the most players of each position one roster may hold. Leave a limit empty for no limit, then
   press **Save limits**.

Slots can't change while a week is in progress. The defaults are 1 QB, 2 RB, 2 WR, 1 TE, 1 FLEX, 1 D/ST, 1 K, 7 bench
and 1 IR, with full-PPR scoring.

### Waivers & trades

<table><tr>
<td width="520"><img src="docs/img/comm-moves.png" width="500" alt="Waiver hours, waiver run time, time zone, trade review hours, veto votes, trade deadline, and the waiver order"></td>
<td>

- **Hours a dropped player stays on waivers**, and the **hour waivers run**.
- **Waivers run on:** the days of the week claims are processed.
- **Time zone:** the clock the league follows.
- **Trade review hours:** how long the league has to object before a trade goes through.
- **Veto votes to cancel a trade.**
- **Trade deadline**, if you want one.
- **Waiver order:** move teams up and down, then press **Save order**. A team that makes a successful claim moves to
  the back.

</td></tr></table>

### Season

<table><tr>
<td width="520"><img src="docs/img/comm-league.png" width="500" alt="Standings tiebreak, schedule and playoffs, and next season"></td>
<td>

- **Standings tiebreak:** how teams with the same record are ordered, for example head-to-head, then point
  differential, then points for. It is locked once the regular season is over.
- **Schedule & playoffs:** **Edit schedule**, **Edit brackets**, or **Import schedule file** to replace the weeks
  that haven't started.
- **Next season:** starts the next season with the same teams, managers, slots, limits and scoring, with empty
  rosters and a draft to set up. The current season is then closed.

</td></tr></table>

### Divisions

<img src="docs/img/comm-divisions.png" alt="The Divisions tab: presets for 1, 2, 4, 6 or 8 divisions, division names, each team's division, and the schedule formats">

- **Presets:** **1**, **2**, **4**, **6** or **8 divisions**, or **any number** and **Split**. A preset you can't use with
  your number of teams is greyed out.
- **Names and teams:** name each division, then pick each team's division. Every team has to be in a division, and no
  division can be empty.
- **Schedule format:** how the regular season is drawn. A format that doesn't fit your divisions and season length is
  greyed out, with the reason under it.

| Format | Who plays whom |
|---|---|
| **Classic** | A double round-robin inside each division when the divisions allow it; otherwise everyone plays everyone in turn. |
| **Balanced** | Everyone plays everyone as evenly as the season allows. Divisions only decide playoff places. |
| **Division only** | Teams play only their own division, as many times as the season needs. |
| **Division twice** | Division rivals twice; the other weeks are spread over the rest of the league. |
| **Division three times** | Division rivals three times, for small divisions; the other weeks are spread over the rest of the league. |
| **Rivalry finish** | Division rivals twice, with every division game saved for the end of the regular season. |

**Save divisions and rebuild the schedule** works until week 1 starts. After that, divisions are fixed, and **Rebuild
remaining weeks** redraws only the weeks that haven't started, in the format you pick. **Edit the schedule by hand**
opens the schedule editor.

### Playoffs

<img src="docs/img/comm-playoffs.png" alt="The Playoffs tab: the format, its options, and a preview of the brackets">

Pick a format, set its options, and the preview below draws the brackets as if the season ended today.

| Format | How teams get in |
|---|---|
| **Top half** | The best teams by record, seeded 1 to N. The top seeds get byes when the field isn't 2, 4, 8 or 16. |
| **Division winners and wild cards** | Every division winner is in and seeded first. The best of the rest fill the wild-card places. |
| **Division play-in** | In each division the top teams go straight in. The next ones play in, best against worst, either within the division or across two divisions. |
| **Wild-card play-in** | Division winners and the best wild cards go straight in. The next wild cards play in, best against worst. |
| **Double elimination** | A winners bracket and a losers bracket: a team is out only after its second loss. The grand final can have a reset game. |

The options:

- **Playoff teams**, **play-in teams**, and for the division formats how many per division.
- **The final lasts** one week or two.
- **Placement games:** none, the top places, or **every place**, so every team plays every playoff week.
- **Teams outside the playoffs:** a **consolation bracket** (the winner advances) and a **punishment bracket** (the loser
  advances, to last place). Name each one. With both, the better half of those teams plays the consolation bracket.

<img src="docs/img/brackets.png" alt="A wild-card play-in, then the championship bracket, placement games, and a punishment bracket">

Everything has to finish by week 18. If it doesn't fit, the tab says how many weeks the regular season can have. The
format can be changed until the first playoff game is played. **Edit single games** opens the Playoffs page, where the
commissioner can change one game's weeks or entrants, or decide a game by hand.

Standings mark where each group ends: byes, the playoffs, the play-in, and the consolation and punishment brackets.

### Teams & invites

<img src="docs/img/comm-people.png" alt="The Teams table: each team's division and status, with New link, Revoke and Edit">

Each team shows its division and its status: **Joined** or **Invited**.

- **New link** makes a fresh invite link for a team that hasn't joined.
- **Revoke** cancels a team's invite link.
- **Edit** changes a team's name and abbreviation.
- **Password reset** (on teams that have joined) makes a one-time link for that manager to choose a new password.
  Gridiron sends no email, so you pass the link on yourself.

### Past seasons

<table><tr>
<td width="520"><img src="docs/img/comm-past.png" width="500" alt="Import past seasons from ESPN or Sleeper"></td>
<td>

Bring in your league's history at any time: before the first season, or later to fill in years you skipped.

- **ESPN:** the league ID, the first and last season, and the two cookies if the league is private.
- **Sleeper:** the league ID, the number after `/leagues/` in your Sleeper league's address. Use the latest season's
  league; the earlier seasons are found from it.

Importing again replaces the history that came in before, so it is safe to re-run. The history pages, records and
player cards use it straight away.

</td></tr></table>

### League & logo, and Hosting

<table><tr>
<td width="50%"><img src="docs/img/comm-branding.png" alt="League name and logo upload"></td>
<td width="50%"><img src="docs/img/comm-hosting.png" alt="Start another league yourself, and host links"></td>
</tr><tr>
<td valign="top"><b>League &amp; logo</b> (site admin): the name at the top of every page, and your logo. The logo can be a PNG, JPEG or WebP up to 2 MB; square works best.</td>
<td valign="top"><b>Hosting</b> (site admin): <b>Start a league</b> runs a second league on this server, such as a test league. A <b>host link</b> lets one other person start their own league here, as its commissioner. Their league is private to its members and never shows on the public pages.</td>
</tr></table>

---

<a id="draft"></a>

## The draft room

Set up the draft in **My Team → Draft**: the number of rounds, the pick clock and the draft order. Start it when
everyone has joined. Managers can draft from the website or the phone app.

<img src="docs/img/draft.png" alt="The draft room with numbered callouts on the clock, commissioner buttons, pick strip, search, filters, player list and roster">

| # | What it is | What it does |
|:-:|---|---|
| 1 | **The clock** | Time left for the pick, who is up, and who your auto pick would be if your time runs out |
| 2 | **Resume / Pause, Undo pick** | Commissioner controls |
| 3 | **Pick strip** | Picks made and picks coming up, round by round |
| 4 | **Search** | Find a player by name |
| 5 | **Position filters** | All, QB, RB, WR, TE, FLEX, D/ST, K, P, HC |
| 6 | **Player list** | Points per season, average per game and games per season over each player's career, scored with **your league's rules**. Click a row for the [player card](#player-card). |
| 7 | **Roster** | Pick any team to see its roster fill up, slot by slot |

The tabs above the list are:
- **Players**: everyone still available.
- **My Rankings**: your own order, overall or by position. Your auto pick follows it.
- **Queue**: the players you want next.
- **Board**: the classic grid of every pick.
- **Pick History** and **Rules**.

---

<a id="player-card"></a>

## The player card

Click a player anywhere (the lineup, the players list, the draft room) to open their card. Every number on it is
worked out from the player's real game history, scored with your league's rules.

<img src="docs/img/player-modal.png" alt="The player card: name, team and bio over a photo, then Profile, Recent Games and Season panels">

- **Profile:** FP+, boom and bust rate, position rank (and projected rank), VORP, average over the last 3 games, and
  floor and ceiling.
- **Recent games**, and the **season** totals.

<table><tr>
<td width="50%"><img src="docs/img/player-modal-charts.png" alt="Points by week and FP+ by week charts"></td>
<td width="50%"><img src="docs/img/player-modal-field.png" alt="Against the Field: the player's career against every player at his position, league starters, rostered players and free agents"></td>
</tr><tr>
<td valign="top"><b>Points by week</b> and <b>FP+ by week:</b> bars coloured by FP+ band, the projection as a dashed line, and the boom and bust bands shaded.</td>
<td valign="top"><b>Vs the Field</b> and <b>Against the Field:</b> the player's whole career compared with every player at his position, and with league starters, rostered players and free agents.</td>
</tr></table>

| Term | Meaning |
|---|---|
| **FP+** | Points scored against the week's projection, compared with every player at the position that week. **100** is average. |
| **Boom / bust** | The share of weeks more than 1.5 standard deviations above (boom) or below (bust) the position's average FP+ |
| **VORP** | Value over a replacement player: points above the best player who would sit on a bench in your league |
| **Starters / rostered** | Worked out from your league's slots and number of teams. The top players at each position fill the starting slots, the best of the rest fill FLEX, and the bench places are shared out in proportion. |

---

<a id="game-day"></a>

## Game day

<table><tr>
<td width="60%"><img src="docs/img/matchup.png" alt="The matchup page: both teams, the live score, win chance and top performers"></td>
<td>

- During NFL games, Gridiron checks ESPN every few seconds, and **scores and saves every 15 seconds**
  (`GRIDIRON_LIVE_INTERVAL`). Open pages update by themselves.
- Every scoring play is saved with its game clock, so the matchup's **win chance** follows the game play by play.
- Each player's lineup spot locks when his game kicks off.
- Waivers run on the days and at the hour set in [Waivers & trades](#manage), in the league's timezone.

</td></tr></table>

---

<a id="phone"></a>

## The phone app

<table><tr>
<td width="33%"><img src="docs/img/phone-roster-tour.png" alt="The phone app's roster screen"></td>
<td width="33%"><img src="docs/img/phone-matchup.png" alt="The phone app's matchup screen"></td>
<td width="33%"><img src="docs/img/phone-draft.png" alt="The phone app's draft room"></td>
</tr></table>

Managers install the Gridiron app, enter your league's address, and sign in with the account they made from their
invite link. The app has its own layout, made for phones: lineup, matchup, players, the draft room, waivers, trades,
chat, standings and the league's history.

The app and its build instructions are at **https://github.com/GetHorizontal63/gridiron_android**.

---

<a id="troubleshooting"></a>

## Troubleshooting

Find your problem below and follow the steps in order.

### 1. The site doesn't open

**Cause:** the container isn't running, the port is wrong, or the machine can't be reached.

1. On the machine, run `docker compose ps`. The `gridiron` service should be **running**.
2. If it isn't, run `docker compose --env-file gridiron.env logs --tail 50 gridiron` and read the last lines.
3. If the logs say the port is in use, change `GRIDIRON_PORT` in `gridiron.env` and run the start command again.
4. Try `http://localhost:<GRIDIRON_PORT>` on the machine itself. If that works but other devices can't open it, the
   problem is the network: check the machine's firewall, or your VPN or tunnel.

### 2. Signing in works, but saving anything fails, or I'm signed out straight away

**Cause:** the site is served over HTTPS, but the settings still expect plain HTTP.

1. Set `GRIDIRON_COOKIE_SECURE=1` in `gridiron.env`.
2. Add your HTTPS address to `GRIDIRON_ALLOWED_ORIGINS`, for example `https://league.example.com`.
3. Run the start command again.

### 3. The player list is empty

**Cause:** the NFL player pool hasn't loaded. It loads within a minute of starting, but only when game-data polling
is on and the machine can reach the internet.

1. Check that `GRIDIRON_POLL=1` in `gridiron.env`.
2. Check the logs (problem 1, step 2) for requests to ESPN and Sleeper, and for errors.
3. Wait a minute and reload the page.

### 4. Scores don't update during games

1. Check that `GRIDIRON_POLL=1`.
2. Check that `GRIDIRON_TZ` is your league's timezone.
3. Reload the page. If scores change after a reload but not by themselves, a proxy in front of the site may be
   holding back live updates. Turn off response buffering for the site in the proxy's settings.

### 5. The ESPN import fails

1. Check the league ID: it is the number after `leagueId=` in your ESPN league's address.
2. For a private league, paste both `espn_s2` and `SWID`, copied while signed in at espn.com. Keep the curly braces
   in `SWID`.
3. Check the seasons. The first season can't be earlier than the league's first season on ESPN.
4. Importing again is safe: it replaces what came in before.

### 6. A manager's invite link doesn't work

**Cause:** each link works once and expires after `GRIDIRON_INVITE_DAYS` days.

1. Go to **Manage League → Teams & invites**.
2. Press **New link** on the team, and send the new link.

### 7. A manager forgot their password

1. Go to **Manage League → Teams & invites**.
2. Press **Password reset** on their team, and send them the link. Gridiron sends no email, so you pass it on.

### 8. Penalties don't take any points away

**Cause:** the four penalty rules start at 0.

1. Go to **Manage League → Scoring**.
2. Set **Penalty Yards** under **Other**, and under **Team defense / special teams**, for example to `-0.1`.
3. Choose the week it takes effect in, and press **Save scoring changes**.

### 9. Saving lineup slots is refused with "… in FLEX"

**Cause:** a team has a player in a slot you are removing, or in FLEX at a position you no longer allow there.

1. Tick **If a team would have too many players, move extras to the bench**, and save again.
2. Or ask that manager to move the player first.
3. Slots can't change while a week is in progress. Wait until the week is over.

### 10. Managers can't connect from the phone app

See **Troubleshooting** in the [Android app's guide](https://github.com/GetHorizontal63/gridiron_android#troubleshooting).

> [!NOTE]
> Still stuck? Run `docker compose --env-file gridiron.env logs --tail 200 gridiron`. When you ask for help, include
> the output and what you clicked.

---

<a id="reference"></a>

## Reference

<a id="settings"></a>

### Settings

Install settings are in `gridiron.env`. `gridiron.env.example` lists every setting with its default.

| Setting | What it does | Default |
|---|---|---|
| `GRIDIRON_DATA` | Folder on the machine that holds the league. **Back it up.** | `./data` |
| `GRIDIRON_PORT` | Port the site is served on | `8080` |
| `GRIDIRON_TZ` | The league's timezone | `America/New_York` |
| `GRIDIRON_POLL` | Game-data polling on (`1`) or off (`0`). The player pool needs it too. | `1` |
| `GRIDIRON_POLL_INTERVAL` | Seconds between game-data checks during games | `5` |
| `GRIDIRON_LIVE_INTERVAL` | Seconds between live-scoring writes at game time | `15` |
| `GRIDIRON_COOKIE_SECURE` | Set to `1` when the site is served over HTTPS | `0` |
| `GRIDIRON_ALLOWED_ORIGINS` | Extra web addresses allowed to make changes, comma-separated | empty |
| `GRIDIRON_SESSION_DAYS` | How long a sign-in lasts, in days | `30` |
| `GRIDIRON_INVITE_DAYS` | How long an invite link stays valid, in days | `14` |

### Backups

Everything is in the data folder:

| File or folder | What it holds |
|---|---|
| `platform.db` | The league: accounts, teams, rosters, scores, transactions and settings |
| `league.db`, `espn/` | Imported history |
| `branding/` | Your logo |
| `export/` | Files the history pages read. They are rebuilt automatically. |

To back up, stop the app (or snapshot the dataset) and copy the folder. To restore, put the folder back and start
the app.

<a id="security"></a>

### Security

- The site is plain HTTP unless you put it behind HTTPS. Plain HTTP is fine on a home network. Before managers sign
  in from outside it, use HTTPS (Tailscale, Cloudflare Tunnel or a reverse proxy) and set
  `GRIDIRON_COOKIE_SECURE=1`.
- Passwords are stored as salted hashes. Sessions, invites and reset links store only a hash of their token.
- Gridiron sends no email. Invites and password reset links are links the commissioner passes on.
- The history pages (standings, records, stats) can be read without signing in. League play (lineups, trades,
  waivers, the draft) needs an account.
- The phone app signs in with a session token instead of a cookie. Signing out ends the session.

### Command line

Every command runs inside the container, as `docker compose exec gridiron python -m app.cli <command>`:

| Command | What it does |
|---|---|
| `migrate` | Create or upgrade the database. This also happens on every start. |
| `create-league` | Make a new league and print its invite links. The browser setup does the same. |
| `import-schedule FILE` | Replace the weeks that haven't started with a schedule file's matchups |

`create-league` options:

| Option | What it sets | Default |
|---|---|---|
| `--name` | League name | required |
| `--season` | NFL season | required |
| `--teams` | Number of teams (even) | `10` |
| `--divisions` | Number of divisions (each must have an even number of teams) | `2` |
| `--regular-weeks` | Length of the regular season | `14` |
| `--playoff-teams-per-division` | Playoff spots per division | `2` |
| `--timezone` | When lineups lock and waivers run | `GRIDIRON_TZ` |

For example:
```bash
docker compose exec gridiron python -m app.cli create-league --name "My League" --season 2026 --teams 10
```
It prints one invite link per team. Put your site's address in front of each one, for example
`http://league.example.com:8080/join?token=...`. Open the first link yourself to become the commissioner, and send
the others to your managers.

### Data sources and credits

| Data | Source |
|---|---|
| Live scores, box scores, play-by-play, team rosters | ESPN's public game data |
| Player rankings and injury status | Sleeper's public data |
| Past seasons | Your ESPN or Sleeper league, imported when you ask |
| Team logos and player photos | ESPN |

NFL scores, stats, team logos and player photos remain their owners' property. Gridiron is not affiliated with ESPN,
Sleeper, the NFL or any team.

### Known limits

- ESPN's and Sleeper's public data isn't an official API. If they change it, live data can stop until Gridiron is
  updated.
- Rules marked **approximate**, including the penalty rules, are read from play-by-play text. They can differ slightly
  from an official box score.
- Player stat history covers the regular season.
- Gridiron sends no email. It has no push notifications outside the app.

<details>
<summary><b>How it works</b></summary>

The server is Python (FastAPI) with one SQLite database. It serves the website and a JSON API. A background loop
does the timed work: it reads NFL game data, scores live games, runs waivers, and keeps the player pool and NFL rosters
up to date. Open pages get live updates over Server-Sent Events.

Scoring is worked out from each game's play-by-play and box score, with the league's rules for that week. A rule
change takes effect from the week you choose, so finished weeks never change.

```
server/
  app/
    main.py            App start-up and the background loop
    config.py          Install settings (gridiron.env)
    cli.py             Command-line tools
    migrations/        Database schema, applied in order on start
    auth/              Accounts, sign-in, sessions, invites, password resets
    setup/             The first-run setup
    leagues/           Leagues, teams, divisions, seasons
    rosters/           Rosters, lineups, slots, FLEX eligibility, the player pool
    scoring/           The rule catalog and the scoring engine
    gamedata/          NFL data from ESPN and Sleeper: games, plays, penalties, rosters
    live/              Live scoring at game time
    matchups/          Schedules and weekly matchups
    brackets/          Playoff brackets
    transactions/      Free agents, waivers, trades
    draft/             The draft room and auto pick
    history/           Player stat history, FP+, VORP, starter and bench roles
    espn/, sleeper/    Importing past seasons
    export/            The history file the history pages read
    social/            Chat, message board, power rankings, achievements, news, draft recap
    notifications/     The notification bell
    hosting/           Extra leagues and host links
    site/              Site name and logo
web/                   The website the server hosts
Dockerfile, docker-compose.yml
gridiron.env.example   Every install setting, with defaults
truenas.yaml           TrueNAS SCALE app definition
docs/img/              Pictures used in this guide
LICENSE                GNU Affero General Public License v3.0
```

</details>

### Licence

Gridiron is free software under the [GNU Affero General Public License v3.0](LICENSE).
You can run, change and share it. If you change it and let other people use your version over a network (for
example, your league's members on your server), you must offer them the source code of your version under the same
licence.

<p align="center"><sub>Gridiron Fantasy Football · self-hosted</sub></p>
