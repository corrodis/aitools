# hep-genesis: install and the `mu2eai` service

For maintainers. Using hep-genesis yourself: [README.md](README.md).

## What is in this folder

The code lives in Mu2e/hep-genesis-agent (private; Mu2e's copy of
HEP-KE/hep-genesis-agent). This folder is what makes it Mu2e's deployment.

| File | What it is |
|---|---|
| `hep-genesis.pin` | The repository and the commit to install. An upgrade is a change of this file. |
| `install.sh` | Installs that commit under a folder: checkout, web UI, Python environment. |
| `setup.sh` | First use: installs if needed, creates your data folder, loads the environment. |
| `env.sh` | Every later shell: the environment only. |
| `site/` | Mu2e settings: MCP servers, model presets, context for the model, `.env` template, version constraints. |
| `automations/` | Automation templates, `<project>/<name>.json`. |
| `bin/` | `hep-genesis-watch`, `hep-genesis-add-automation`. |
| `systemd/` | The `systemd --user` units for a service account: all automations, and the web UI. |
| `log-session.py` | Usage logger: a chat's totals in the shared `usage.sessions` format. |

## Install or upgrade

Needs git access to the private repository, and node (>= 20) with npm for
the web UI.

```bash
harness/hep-genesis/install.sh <install>            # the pinned commit
harness/hep-genesis/install.sh <install> --no-ui    # automations only: no node needed
```

This creates `<install>/releases/<release>/` and points `<install>/current`
at it; the newest two releases are kept. A release is named after the
hep-genesis commit and the last aitools commit that changed this folder, so
a change of the harness alone (a template, a unit, the logger) is a new
release too; asking for one that is there already just makes it current. The install is self-contained: it
carries its own copy of `env.sh`, `site/`, `automations/` and `systemd/`,
and `VERSION` names both commits. To roll back, repoint `current`:

```bash
ln -sfn releases/<older release> <install>/current
```

To upgrade, set `ref=` in `hep-genesis.pin` to the new commit, commit that,
and run `install.sh` again.

**Where.** The repository is private, and CVMFS is readable by anyone, so the
install belongs on `/exp/mu2e/app` (readable by the `mu2e` group), not on
CVMFS.

**As another account** (`mu2eai`), git needs read access too: a read-only
deploy key on the repository, as that account's ssh key.

## Automations as a service (`mu2eai`)

An automation is a file, `<project>/watches/<name>.json` in the data folder:
what to check, when it fires, and the chat it then starts (prompt, project,
model, which MCP servers the chat may use). The templates here limit their
chats to read-only servers; a chat started by the service never gets coding
tasks.

```bash
I=/exp/mu2e/app/users/mu2eai/hep-genesis          # the install
D=/exp/mu2e/data/users/mu2eai/hep-genesis         # the service's data

harness/hep-genesis/install.sh $I --no-ui
mkdir -p $D && chmod 700 $D
cp $I/current/site/env.template $D/.env && chmod 600 $D/.env   # then: model endpoint + key, MIKEY_TOKEN

$I/current/systemd/install-unit.sh --data-dir $D --env-file $D/.env
loginctl enable-linger                            # once per account

# put the automations in place, then start the one service that runs them all
export HEP_PROJECTS_DIR=$D/projects
$I/current/bin/hep-genesis-add-automation dqm-alarm/dqm-alarms.json
systemctl --user enable --now hep-genesis-automations
```

```bash
systemctl --user status hep-genesis-automations
journalctl --user -u hep-genesis-automations -f -o cat    # every line starts with <project>/<name>
systemctl --user restart hep-genesis-automations          # a new automation, or an upgrade
```

One process runs every automation file of the data folder
(`hep-genesis-agent --watch-all`). What needs a restart and what does not:

| Change | Takes effect |
|---|---|
| Edit an automation (web form, or its file) | by itself, within seconds |
| `"enabled": false` in its file (Enabled in the form) | by itself: that one ends |
| A new automation, or one enabled again | on a restart of the service |
| A new release | on a restart of the service |

Use a model endpoint with a key (Fermilab LiteLLM) for the service: a Globus
login to ALCF expires after 30 days, and an automation firing at night would
then fail. A restart repeats nothing, and does not stop chats that are
already running.

### Digests in Slack

The templates `docdb-digest/docdb-daily.json` and `docdb-weekly.json` end
with a post to a Slack channel. The tool for that comes from the Slack MCP
server ([mcp/slack](../../mcp/slack/README.md), "Posting"), run over stdio
by hep-genesis itself, with its own list of channels. It is an entry in the
data folder's `servers.json`, switched off, so that no chat has it; an
automation that names it in its `servers` gets it all the same.

```bash
P=/exp/mu2e/app/users/mu2eai/mcp/slack-post       # an install for posting only
mcp/slack/scripts/install.sh $P <tag>             # ignore its "next steps": no service is needed
# the bot token into $P/token (mode 600); invite the bot to the channel
SLACK_BOT_TOKEN=$(cat $P/token) SLACK_MCP_CHANNELS=<channel> SLACK_MCP_POST_CHANNELS=<channel> \
  $P/current/.venv/bin/slack-mcp --check          # lists the channel under "posting: to"
```

The entry, in `"servers"` of `$D/servers.json` (it is read at every chat's
start; nothing needs a restart):

```json
{
  "name": "slack-digest",
  "transport": "stdio",
  "enabled": false,
  "command": "<P>/current/.venv/bin/slack-mcp-stdio",
  "env": {
    "SLACK_BOT_TOKEN": {"file": "<P>/token"},
    "SLACK_MCP_CHANNELS": "<channel>",
    "SLACK_MCP_POST_CHANNELS": "<channel>",
    "SLACK_MCP_POST_LOG": "<P>/posts.jsonl",
    "SLACK_MCP_POST_DRY_RUN": "1"
  }
}
```

- **The channel** is named in three places that must agree: the two lists of
  the entry, and the prompt of each template (`mu2e-ai-test` as shipped). The
  server posts to no other channel, whatever a prompt says.
- **`SLACK_MCP_POST_DRY_RUN`**: with `1` nothing is posted and the chat shows
  what would have been. Try a changed prompt that way, then remove the line.
- **Reading** (`SLACK_MCP_CHANNELS`) is what lets the weekly digest read the
  daily ones of its week.
- **A post that has to go**: `$P/current/.venv/bin/slack-mcp --delete <permalink>`
  with the bot token in the environment; the permalinks of everything posted
  are in `posts.jsonl`.

Then the automations, as above:

```bash
$I/current/bin/hep-genesis-add-automation docdb-digest/docdb-daily.json
$I/current/bin/hep-genesis-add-automation docdb-digest/docdb-weekly.json
systemctl --user restart hep-genesis-automations
```

The daily one runs Tuesday to Saturday, for Monday to Friday; the weekly one
on Monday covers the weekend.

### The web UI of the service

To read the chats the automations start, and to edit the automations in a
form, run the web UI on the same data folder as a second service:

```bash
$I/current/systemd/install-unit.sh --data-dir $D --env-file $D/.env --web-port 8200 --web-no-token
systemctl --user enable --now hep-genesis-web
```

```bash
ssh -L 8200:localhost:8200 mu2eai@mu2eaigpvm01      # then open http://localhost:8200/
journalctl --user -u hep-genesis-web -n 20 -o cat
```

- **It listens on the machine itself only** (127.0.0.1), on port 8200. MCP
  servers use 80XX there.
- **`--web-no-token`: no login.** Everyone who can log in to the machine can
  use it, and acts as the service account in it: chats, automations, model
  settings, and MCP servers. Adding a stdio server there starts a command as
  the service account, so this is command access for every local account,
  whatever `HEP_CODING` says. Use it only where that is acceptable; leave the
  option out to keep the token (the link with it is then in the journal, new
  at every start).
- **No coding tasks**, as for the automations: a chat there cannot run
  commands. `install-unit.sh` refuses an `.env` that sets `HEP_CODING`.
- **Restarting it does not touch the automations**, and the other way round.

#### Behind the site's proxy

The experiment's web server can serve the UI under a path of its own host,
behind the site login: `https://mu2e-exp.fnal.gov/ai/chat/` forwarded to
port 8200 of this machine. Register the web unit with the proxy's address
and the public address:

```bash
$I/current/systemd/install-unit.sh --data-dir $D --env-file $D/.env --web-port 8200 --web-no-token \
    --web-host 0.0.0.0 --web-allow <address of the proxy> \
    --web-base-path /ai/chat --web-public-origin https://mu2e-exp.fnal.gov
systemctl --user restart hep-genesis-web
journalctl --user -u hep-genesis-web -n 20 -o cat     # a "proxy: served under /ai/chat at ..." line
```

- **`--web-host` with `--web-allow`**: the server listens on the network
  and lets in the proxy only. The machine itself is always let in, so the
  ssh tunnel above keeps working (`http://localhost:8200/`).
- **`--web-base-path`**: the path the proxy serves it under. The proxy may
  take the path off or leave it on; both work.
- **`--web-public-origin`**: the address users open. Without it, a proxy
  that does not pass the host name on gives a page that loads and then
  refuses every action; the page says so in a red message.
- **`--web-no-token` here means the site login is the only login.** Everyone
  who passes it acts as the service account in the UI. All users see all
  chats.
- **Set an administrator password** in the `.env`, so that not everyone can
  change the server: `HEP_WEB_ADMIN_PASSWORD=<at least 8 characters>`. Users
  then have chats, projects and the model of their own chat; models, MCP
  servers, automations and settings need the login under Settings. Without
  it every user can add an MCP server, which starts a command as the
  service account.
- The connection between the proxy and this port is plain http.

With the UI under `mu2e-exp.fnal.gov`, other pages on that host can start
a chat with a question and their own data: see
[START-A-CHAT.md](START-A-CHAT.md).

Optional, in the `.env`: `HEP_AUTO_REPORT=research` builds the PDF session
report after research runs only, not after every quick answer.

## Usage logging

Every chat's usage (model, model calls, tokens, tool names; no user, no
content) is written to `<data folder>/log/usage.jsonl` in the shared
`usage.sessions` format, as in the other harnesses, and sent to the
[usage log service](../usage/server/README.md) (`LOG_URL`, set by `env.sh`;
empty switches it off). The service account also
sends it to Postgres, with these two lines in `$D/.env`:

```bash
LOG_PG_DSN=postgresql://ifdb11:5477/mu2e_ai_prd
KRB5CCNAME=/tmp/krb5cc_18199_auto
```

`$I/current/venv/bin/python $I/current/usage/log-session.py --check` says
where records go and tries the database.
