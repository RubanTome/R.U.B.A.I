# Run R.U.B.A.I with a local model and plugins

R.U.B.A.I can think with a small model running on your own computer (through
[Ollama](https://ollama.com)) and still reach your notes and mails, through
**plugins**: MCP servers, the same kind of connectors Claude uses.

Everything is set up in the **Agent** page: <http://localhost:8000/agent>.

## 1. Install Ollama and a model

1. Install Ollama from <https://ollama.com/download> and start it (on Windows
   it runs in the system tray).
2. In the Agent page, pick **Ollama** under *Brain*, then download a model
   under *Get a model*. Or in a terminal:

   ```powershell
   ollama pull ministral-3:3b   # Mistral, ~3 GB, fast on any PC
   ollama pull ministral-3:8b   # Mistral, ~6 GB, smarter, 8 GB+ of RAM
   ```

3. Pick the model card. Only models marked **Tools** can use plugins.

**Context** sets how much text the model keeps in mind (tokens). Plugins'
tool definitions are sent with every question, so the page shows how much of
the context they take. 8k is a good start; raise it to 16k if you turn many
tools on (it needs more memory and is slower on a CPU).

## 2. Connect plugins

Under *Plugins*, *Add a plugin*:

| Plugin | What you need |
|---|---|
| **Notion** | [Node.js](https://nodejs.org), and a Notion integration secret: create an internal integration at <https://www.notion.so/profile/integrations>, then share your pages with it (*... > Connections*). The secret of the Brain page (`RUBAI_NOTION_TOKEN`) is used if you leave the field empty. |
| **Gmail** | Node.js and a Google OAuth client (`gcp-oauth.keys.json` in `~/.gmail-mcp`), then sign in once: `npx -y @gongrzhe/server-gmail-autoauth-mcp auth`. Community server, no longer maintained by its author. |
| **OneNote** and the rest | **From Claude Code** imports the MCP servers you added with `claude mcp add --scope user` (stored in `~/.claude.json`). |
| **Custom server** | Any MCP server: a command started on this computer (stdio) or an address (Streamable HTTP). |

The connectors of your Claude account (claude.ai: Notion, Gmail...) stay with
Claude: they need your Claude sign-in, so they only work with the
`claude-code` brain.

Each plugin card shows its state (Starting, Connected, Error with what the
server said) and, unfolded, its secrets and its tools:

- the checkbox gives a tool to the model or not (fewer tools = a faster,
  sharper small model). Ready-made plugins start with their main tools only;
- **Reads** tools run at once; **Asks first** tools change your data and wait
  for your "yes"; click the lock to trust a tool you consider harmless.

What a server prints goes to `~/.rubai/plugins/<id>.log`.

## Security

- **Secrets never reach the browser.** The page sends a secret once, the
  server stores it and only ever answers "set" or "missing".
- **Where secrets live**: in your system's credential vault through
  [keyring](https://pypi.org/project/keyring/) (Windows Credential Manager,
  macOS Keychain, Secret Service), else in `~/.rubai/secrets.json`, readable by
  your user only. `RUBAI_SECRETS=keyring|file` forces one. `~/.rubai` is
  outside the repository: nothing secret can be committed.
- **Imported servers**: every environment variable of a server imported from
  Claude Code is treated as a secret (moved to the vault, hidden in the page).
  Arguments that look like keys are masked in the page.
- **Least environment**: a local server gets only the basic variables
  (PATH, HOME...), proxy settings, and its own secrets, never R.U.B.A.I's
  (your Claude or Notion keys stay out of other servers).
- **Changes need your yes**: a tool that sends, creates, updates or deletes
  is refused until your next message is a "yes" ("oui", "vas-y"...), for that
  answer only, like with Claude Code. It is guessed from the tool's
  annotations and its name; an unknown name counts as a change.
- **Only from this computer**: the plugin and download endpoints refuse
  requests from another web site (Origin) or another host name (DNS
  rebinding). Keep `RUBAI_HOST=127.0.0.1` (the default).
- **Only add servers you trust**: a local MCP server runs with your rights.

## Files

| File | What |
|---|---|
| `rubai/ollama.py` | Ollama brain (native API: context, no thinking, model details, downloads) |
| `rubai/plugins.py` | Plugins: presets, MCP connections, tools, import from Claude Code |
| `rubai/secrets_store.py` | The vault for plugin secrets |
| `rubai/tools.py` | Runs skills and plugin tools for the brains, with the confirmation rule |
| `web/agent.*` | The Agent page |
| `~/.rubai/plugins.json` | Your plugins (no secret in it) |
| `~/.rubai/preferences.json` | Brain, model per brain, Ollama context |
