# The dashboard (Pantheon AI Ecosystem)

[Wiki home](README.md) · User guide

Pantheon AI Ecosystem is the stack's control panel. Start it with `stack stackui` and open
`http://localhost:7863`, or `http://<host>.local:7863` from a phone or another computer on the
LAN.

> **No login.** Anyone on your home network can drive it, the same as every other app in the
> stack. Writes are protected against other web pages (cross-site requests are refused), but not
> against people on the LAN.

## Layout

- **Toolbar:** the brand, whether the backends are running ("running", "stopped" or "N of M up"),
  **Start backends** / **Stop backends**, the separate **Start at boot** toggle, and the two
  workspaces.
- **Sidebar:** the screens of the current workspace. The theme swatches are at its foot.
- **Console** (bottom): opens when an action runs and streams its output. Only one action runs at
  a time; while it does, every button that could start another is disabled.

![The Overview screen: Hermes with where each capability is served, the Oracle, KoboldCPP, Morpheus, Fortuna and Mimir cards with what each has loaded, and the GPU](images/overview.png)

## Workspaces and screens

**Infrastructure** (the landing page)

| Screen | What you can do |
|---|---|
| Overview | Hermes, the router (where each capability is served, route text to Halo), one card per capability (text, image and sound, decision, database) with what it has loaded, and the GPU's memory and load. Drag a card by its title to move it, fold it to its title with the arrow beside its status; see [Arranging the backend cards](#arranging-the-backend-cards) |
| Language models | KoboldCPP's GGUFs: pick one, set GPU layers and the context window, delete; **Find on HuggingFace**; the **Fortuna** tab |
| Image and audio | ComfyUI's checkpoints, LoRAs, VAEs, diffusion models and text encoders; find more on Civitai or HuggingFace |
| VRAM planner | Live GPU memory, **Release ComfyUI VRAM**, **Release text model VRAM** / **Restore text model**, and how many layers of a GGUF fit next to a checkpoint and Fortuna |
| Logs | Follow any app's logs live |
| Custom nodes | ComfyUI node pins versus what is checked out; re-pin |
| Doctor | `stack doctor`'s report |
| About | The release you're on, whether a newer one is out, how to update, and links to this wiki, the source, releases, the changelog and issues |

![The VRAM planner: the GPU's memory now, and how many layers of a GGUF fit next to a checkpoint and Fortuna](images/vram-planner.png)

![About: the release you're on, how to update, and links to the wiki, source, releases, changelog and issues](images/about.png)

**Frontends:** the installed apps with Start/Stop/Logs, links (HTTPS where the app offers it), and
any `frontend.json` problems. Each card says **Official** (installed from the official list) or
**Custom** (one you cloned yourself, or a fork), and has **Update** and **Remove** buttons. Below
them, **Available** lists the official frontends you haven't installed, each with an **Install**
button, or the reason it can't be installed here. **From a git URL** installs any other frontend
from its repo, from any computer on your local network, with the dashboard opened by the
stack machine's address or local name (`http://192.168.1.x:7863`, `http://halo:7863`,
`halo.local`). It runs code nobody reviewed, so a request from outside the network, or from
another website, is refused. Every one of these asks first, and its output streams in the console, like any other
action. See [Frontends](frontends.md).

![The Frontends workspace: installed apps with Start, Stop, Logs, Update and Remove, the official frontends still available, and install from a git URL](images/frontends.png)

**Credentials** (in the Frontends workspace): the read-only tokens the stack uses for private
repos, one card per host or owner (`github.com/OWNER`). The token itself is never shown: you see
its last four characters, when it was added and last used, and which installed frontends it
covers. **Test** tries it on those frontends (and, on GitHub, says whether GitHub still accepts
it and when it expires); **Remove** forgets it. **Add a token** saves one for a repo's owner.
Adding and removing work only from your local network, like installing from a URL. A frontend
card whose repo can't be reached shows **No access?**, which opens this screen with its URL
filled in.

**Accounts** (in the Frontends workspace): a new password for someone who can't sign in to a
frontend, Whimsy V2 for one. Give the account's name (the first one is usually `admin`) and the new
password twice, 10 to 256 characters. The account is signed out everywhere, any wait after failed
sign-ins is lifted, and its next sign-in says the password was reset. Like adding a token, this
works only from your local network. In a terminal: `stack password NAME`.

The URL keeps your place (`#/llms`, `#/vram` …), so a reload or a bookmark returns to the same
screen.

## Arranging the backend cards

The Overview's cards can be rearranged, in the browser you use:

- **Move** a card by dragging its title. The others make room; heights follow what each card
  shows, so nothing needs resizing.
- **Fold** a card with the arrow at the right of its title. It keeps its name and its up/down
  status; the arrow opens it again. A card can't be removed: every backend the stack runs keeps
  its card.
- **Reset layout** (top right of the section) puts every card back in its place, unfolded.
- The arrangement is saved in this browser only, like the theme. Another computer or phone keeps
  its own.
- On a narrow screen (a phone) the cards stack in one column in your order and can't be dragged
  there. Back at full width each is where you left it.

## Things worth knowing

- **Choosing a model never restarts anything.** It is saved for the next start, and the screen
  and the card offer a restart when what's loaded differs. See [Models](models.md).
- **Downloads** run one at a time in a strip at the top; cancelling keeps the partial file, and
  starting again resumes it.
- **Update badge:** when a newer release is out, an **Update** button appears in the toolbar and
  opens About. The check asks GitHub at most every 6 hours. A private fork needs a saved token with read
  access (`stack credential add https://github.com/OWNER/REPO`); without one, About says so, and `stack version --check` in a
  terminal does the same check with your own git login.
  `STACK_UPDATE_CHECK=off` turns it off.
- **Doctor from the dashboard:** two checks always fail from inside its container (the NVIDIA
  CDI spec and the systemd unit file). Run `stack doctor` in a terminal for those.

## Themes

The swatches at the foot of the sidebar pick a theme: **Bone, Ember, Moss, Dusk, Harbor** (five dark
colourways) or **Daylight** (light). The choice is remembered per
browser. Until you pick one, the page follows your system: Harbor in dark mode, Daylight in light
mode.
