"""Image models: what ComfyUI loads (checkpoints, LoRAs, VAEs, diffusion models, text
encoders), and Civitai + HuggingFace search.

**Installed** — one row per file in the three collections this app can write, plus a
summary of every folder under ComfyUI/models (the ~70 GB walk is cached 30 s server-side).

**Find on Civitai** — Civitai keeps model → version → file, and picking the *version*
(SD 1.5 vs SDXL, v1.8 vs v2) is the real decision, so the file list shows the version and
its base model on every row rather than flattening them away. The browser sends a version
id and a filename; the download URL is looked up server-side.

**Find on HuggingFace** — repo → .safetensors files. HuggingFace repos are not laid out
for ComfyUI: each file gets a suggested folder (sure when the repo's own folder names it,
a guess from the filename otherwise) that "Save into" can change, and diffusers parts,
shards and generic names are shown but refused, with the reason (hub.image_file).
Selecting a file reads its tensor index (one byte-range request, hub.inspect), which
replaces the filename guess with what the file actually holds.
"""
from __future__ import annotations

from urllib.parse import quote

import js

from wapyt import (
    ColumnConfig,
    DataTable,
    DataTableConfig,
    TabConfig,
    TableAction,
    TabWidget,
    TabWidgetConfig,
    Toolbar,
    ToolbarButton,
    ToolbarConfig,
    ToolbarSpacer,
    message,
)

from services.models_api import ModelsApi
from ui.common import Listeners, by_id, container_of, esc, failed, fmt_bytes, link, search_url, spawn, toast
from ui.llms import _div

_KINDS = {"checkpoint": "Checkpoint", "lora": "LoRA", "vae": "VAE",
          "diffusion_model": "Diffusion model", "text_encoder": "Text encoder"}
_KIND_ICON = {"checkpoint": "mdi-cube-outline", "lora": "mdi-tune-variant", "vae": "mdi-palette-swatch-outline",
              "diffusion_model": "mdi-blur", "text_encoder": "mdi-format-text"}
_TABS = ("installed", "find", "hf")
# Civitai type -> our collection key
_CIVITAI = {"Checkpoint": "checkpoint", "LORA": "lora", "VAE": "vae"}
_BASES = ["", "SD 1.5", "SDXL 1.0", "Pony", "Illustrious", "Flux.1 D", "Flux.1 S", "SD 3.5"]


def _wire_filter(table, columns: tuple, empty: str) -> None:
    """A file list's filter box: typing drops a selection it hides (Download would act on a
    row you can't see) and an empty result says it is the filter, not the repo. ``columns``
    are the table's column ids, the ones the widget matches."""
    def changed(payload) -> None:
        needle = table.su_filter = str((payload or {}).get("value") or "")
        _set_empty(table, table.su_empty)
        rows = table.get_selected_rows()
        if needle and rows and not any(needle in str(rows[0].get(c) or "").lower()
                                       for c in columns):
            table.clear_selection()

    table.su_empty, table.su_filter = empty, ""
    table.on_filter(changed)


def _set_empty(table, empty: str) -> None:
    table.su_empty = empty
    table.set_empty_text("No files match the filter." if table.su_filter and table.get_rows()
                         else empty)


def _fresh_filter(table, empty: str) -> None:
    """Clear the filter for a new list of files, and set what an empty one says."""
    table.su_filter = ""                        # set_filter doesn't fire the filter event
    table.set_filter("")
    _set_empty(table, empty)


class ImagesView:
    def __init__(self, app, tab: str = "installed", **_):
        self.app = app
        self.listeners = Listeners()
        self.results: dict = {}
        self.model = None
        self.hf_repo = ""
        self.hf_seen: dict = {}            # path -> hub.inspect() result for this repo
        self._first_tab = tab

    def mount(self, root) -> None:
        page = _div(root, "su-page su-fill")
        _div(page, "su-page-head",
             '<h1>Image models</h1>'
             '<span class="su-dim" id="img-dir">Model files for ComfyUI</span>')
        host = _div(page, "su-tabs-host")
        self.tabs = TabWidget(TabWidgetConfig(tabs=[
            TabConfig(id="installed", title="Installed", icon="mdi-harddisk"),
            TabConfig(id="find", title="Find on Civitai", icon="mdi-magnify"),
            TabConfig(id="hf", title="Find on HuggingFace", icon="mdi-magnify-scan"),
        ], active=self._first_tab if self._first_tab in _TABS else "installed"),
            container=host)
        self._mount_installed(container_of(self.tabs.get_cell("installed")))
        self._mount_find(container_of(self.tabs.get_cell("find")))
        self._mount_hf(container_of(self.tabs.get_cell("hf")))
        spawn(self.load(), "load images")

    def unmount(self) -> None:
        self.listeners.clear()

    def apply_args(self, tab: str = "", **_) -> None:
        if tab:
            self.tabs.set_active(tab)

    def on_download_finished(self, d: dict) -> None:
        if d.get("kind") in _KINDS:
            spawn(self.load(), "reload images")

    # --- installed -------------------------------------------------------------
    def _mount_installed(self, cell) -> None:
        col = _div(cell, "su-col")
        _div(col, "su-status", '<span class="su-dim">loading…</span>').id = "img-summary"
        self.tb = Toolbar(ToolbarConfig(label="Installed image models", items=[
            ToolbarButton(id="page", label="Source", icon="mdi-open-in-new", disabled=True),
            ToolbarButton(id="delete", label="Delete", icon="mdi-delete-outline",
                          variant="danger", disabled=True),
            ToolbarSpacer(),
            ToolbarButton(id="refresh", label="Refresh", icon="mdi-refresh", show_label=False),
        ]), container=_div(col, "su-toolbar-host"))
        self.tb.on_click(lambda p: self._action((p or {}).get("id")))
        self.table = DataTable(DataTableConfig(
            columns=[
                ColumnConfig(id="kind_text", header="Kind", icon_by="icon", width="14%"),
                ColumnConfig(id="name", header="File", width="56%"),
                ColumnConfig(id="size_text", header="Size", sort_by="size", align="right",
                             width="14%"),
                ColumnConfig(id="source", header="Source", width="16%"),
            ],
            id_field="rid", selection="single", sort_by="kind_text",
            filterable=True, filter_placeholder="Filter files…",
            empty_text="No image models yet — find some on Civitai or HuggingFace.",
            context_actions=[
                TableAction(id="page", label="Source page", icon="mdi-open-in-new"),
                TableAction(separator=True),
                TableAction(id="delete", label="Delete…", icon="mdi-delete-outline", danger=True),
            ],
        ), container=_div(col, "su-table-host"))
        self.table.on_select(lambda _p: self._sync())
        self.table.on_action(lambda p: self._action((p or {}).get("action"), (p or {}).get("id")))

    async def load(self) -> None:
        self.table.set_busy(True)
        r = await ModelsApi().images_async()
        self.table.set_busy(False)
        if failed(r, "list the image models"):
            return
        c = r.get("comfyui") or {}
        by_id("img-dir").textContent = f"Model files for ComfyUI · {c.get('dir')}"
        chips = "".join(
            f'<span class="su-chip"><b>{esc(k["kind"])}</b> {int(k["count"])} · '
            f'{fmt_bytes(k["size"])}</span>' for k in c.get("kinds") or [])
        d = r.get("disk") or {}
        by_id("img-summary").innerHTML = (
            f'<span>{fmt_bytes(c.get("total"))} in ComfyUI/models</span>{chips}'
            f'<span class="su-dim">{fmt_bytes(d.get("free"))} free on disk</span>')
        self.table.set_rows([{
            **f,
            "rid": f'{f["kind"]}/{f["name"]}',
            "kind_text": _KINDS.get(f["kind"], f["kind"]),
            "icon": _KIND_ICON.get(f["kind"], "mdi-file-outline"),
            "size_text": fmt_bytes(f.get("size")),
            "source": "Civitai" if "civitai" in (f.get("url") or "") else
                      ("HuggingFace" if f.get("url") else "—"),
        } for f in r.get("files") or []])
        self._sync()

    def _sync(self) -> None:
        none = not self.table.get_selected_rows()
        self.tb.set_disabled("page", none)
        self.tb.set_disabled("delete", none)

    def _action(self, action, rid=None) -> None:
        if action == "refresh":
            spawn(self.load(), "load images")
            return
        row = self.table.get_row(rid) if rid else ((self.table.get_selected_rows() or [None])[0])
        if not row:
            return
        if action == "page":
            js.window.open(row.get("url") or search_url(row["kind"], row["name"]), "_blank",
                           "noopener,noreferrer")
            if not row.get("url"):
                toast("No recorded source for this file — opened a Civitai search.", "info")
        elif action == "delete":
            spawn(self._delete(row), "delete image model")

    async def _delete(self, row: dict) -> None:
        if not await message.confirm(
                f"Delete {row['name']}? This frees {fmt_bytes(row.get('size'))} and cannot be "
                "undone.", title=f"Delete {row['kind_text']}", ok_text="Delete", danger=True):
            return
        r = await ModelsApi().delete_async(row["kind"], row["name"])
        if failed(r, f"delete {row['name']}"):
            return
        toast(f"Deleted {row['name']} — freed {fmt_bytes(r.get('freed'))}", "success")
        await self.load()

    # --- find ------------------------------------------------------------------
    def _mount_find(self, cell) -> None:
        col = _div(cell, "su-col")
        types = "".join(f'<option value="{t}">{label}</option>' for t, label in
                        (("Checkpoint", "Checkpoints"), ("LORA", "LoRAs"), ("VAE", "VAEs")))
        bases = "".join(f'<option value="{esc(b)}">{esc(b or "Any base model")}</option>'
                        for b in _BASES)
        _div(col, "su-searchbar",
             '<i class="mdi mdi-magnify"></i>'
             f'<select id="cv-type">{types}</select>'
             f'<select id="cv-base">{bases}</select>'
             '<input id="cv-q" type="search" autocomplete="off" '
             'placeholder="Search Civitai — absolutereality, juggernaut, detail tweaker…">'
             '<button class="su-btn su-primary" id="cv-go">Search</button>')
        self.listeners.on(by_id("cv-go"), "click", lambda _e: self._search())
        self.listeners.on(by_id("cv-q"), "keydown",
                          lambda e: self._search() if e.key == "Enter" else None)

        split = _div(col, "su-split")
        left = _div(split, "su-split-left")
        self.models = DataTable(DataTableConfig(
            columns=[
                ColumnConfig(id="name", header="Model", icon_by="icon", width="50%"),
                ColumnConfig(id="creator", header="Creator", width="22%"),
                ColumnConfig(id="dl_text", header="Downloads", sort_by="downloads",
                             align="right", width="18%"),
                ColumnConfig(id="nsfw_text", header="", width="10%"),
            ],
            id_field="id", selection="single", sort_by="downloads", sort_dir="desc",
            empty_text="Search for a model to see results.",
        ), container=_div(left, "su-table-host"))
        self.models.on_select(lambda p: self._pick((p or {}).get("id")))

        right = _div(split, "su-split-right")
        _div(right, "su-status",
             '<span class="su-dim">Pick a model to see its versions and files.</span>').id = "cv-model"
        self.ftb = Toolbar(ToolbarConfig(label="Files", items=[
            ToolbarButton(id="dl", label="Download", icon="mdi-download", variant="primary",
                          disabled=True),
            ToolbarButton(id="vpage", label="Version page", icon="mdi-open-in-new",
                          disabled=True),
        ]), container=_div(right, "su-toolbar-host"))
        self.ftb.on_click(lambda p: self._file_action((p or {}).get("id")))
        self.files = DataTable(DataTableConfig(
            columns=[
                ColumnConfig(id="version", header="Version", width="26%"),
                ColumnConfig(id="base", header="Base", width="16%"),
                ColumnConfig(id="name", header="File", icon_by="icon", width="42%"),
                ColumnConfig(id="size_text", header="Size", sort_by="size", align="right",
                             width="16%"),
            ],
            id_field="fid", selection="single", sortable=False,
            filterable=True, filter_placeholder="Filter files…",
            empty_text="No files yet.",
            context_actions=[
                TableAction(id="dl", label="Download", icon="mdi-download"),
                TableAction(id="vpage", label="Version page", icon="mdi-open-in-new"),
            ],
        ), container=_div(right, "su-table-host"))
        self.files.on_select(lambda _p: self._sync_files())
        _wire_filter(self.files, ("version", "base", "name", "size_text"), "No files yet.")
        self.files.on_action(lambda p: self._file_action((p or {}).get("action"),
                                                         (p or {}).get("id")))

    def _search(self) -> None:
        q = str(by_id("cv-q").value or "").strip()
        if q:
            spawn(self._run_search(q, str(by_id("cv-type").value), str(by_id("cv-base").value)),
                  "civitai search")

    async def _run_search(self, q: str, model_type: str, base: str) -> None:
        self.models.set_busy(True)
        r = await ModelsApi().civitai_search_async(q, model_type, base)
        self.models.set_busy(False)
        # Civitai's own error text is surfaced as is: "503: search is temporarily
        # overloaded" tells you to wait, a bare 503 sends you debugging this client.
        if failed(r, "search Civitai"):
            return
        self.results = {str(m["id"]): m for m in r.get("results") or []}
        self.models.set_empty_text("Nothing found.")
        self.models.set_rows([{
            "id": str(m["id"]), "name": m.get("name") or "", "creator": m.get("creator") or "",
            "downloads": m.get("downloads") or 0,
            "dl_text": f"{int(m['downloads']):,}" if m.get("downloads") else "—",
            "nsfw_text": "nsfw" if m.get("nsfw") else "",
            "icon": _KIND_ICON.get(m.get("kind"), "mdi-cube-outline"),
        } for m in self.results.values()])
        self.files.set_rows([])
        _fresh_filter(self.files, "No files yet.")
        self.model = None
        self._sync_files()

    def _pick(self, model_id) -> None:
        m = self.results.get(str(model_id or ""))
        if not m:
            return
        again = self.model is m                 # the same model clicked again keeps its filter
        self.model = m
        page = f"https://civitai.com/models/{int(m['id'])}"
        by_id("cv-model").innerHTML = (
            f'<b>{esc(m.get("name"))}</b> {link(page, "model page")} '
            '<span class="su-dim">licence, trigger words and examples are on its page</span>')
        rows = []
        for v in m.get("versions") or []:
            for f in v.get("files") or []:
                rows.append({
                    "fid": f'{v["id"]}/{f["name"]}',
                    "version_id": v["id"], "version": v.get("name") or f'version {v["id"]}',
                    "base": v.get("base") or "", "name": f["name"], "size": f.get("size") or 0,
                    "size_text": fmt_bytes(f.get("size")),
                    "icon": "mdi-star" if f.get("primary") else "mdi-file-outline",
                    "icon_title": "primary file" if f.get("primary") else "",
                    "disk_ok": f.get("disk_ok"),
                })
        if not again:
            _fresh_filter(self.files, "No files yet.")
        self.files.set_rows(rows)
        self._sync_files()

    def _sync_files(self) -> None:
        rows = self.files.get_selected_rows()
        self.ftb.set_disabled("vpage", not rows)
        self.ftb.set_disabled("dl", not rows or rows[0].get("disk_ok") is False)

    def _file_action(self, action, fid=None) -> None:
        row = self.files.get_row(fid) if fid else ((self.files.get_selected_rows() or [None])[0])
        if not row or not self.model:
            return
        if action == "vpage":
            js.window.open(f"https://civitai.com/models/{int(self.model['id'])}"
                           f"?modelVersionId={int(row['version_id'])}", "_blank",
                           "noopener,noreferrer")
        elif action == "dl":
            if row.get("disk_ok") is False:
                toast("Not enough free disk for that file.", "error")
                return
            spawn(self._download(row), "civitai download")

    async def _download(self, row: dict) -> None:
        kind = _CIVITAI.get(self.model.get("type") or "", self.model.get("kind") or "checkpoint")
        if not await message.confirm(
                f"Download {row['name']} ({fmt_bytes(row['size'])}) — {row['version']}, "
                f"{row['base'] or 'unknown base'} — into ComfyUI's {_KINDS.get(kind, kind)}s?",
                title="Download model", ok_text="Download"):
            return
        r = await ModelsApi().download_civitai_async(int(row["version_id"]), row["name"], kind)
        # Civitai gates many files behind an account now (CIVITAI_TOKEN); the error says so.
        if failed(r, "start the download"):
            return
        self.app.watch_download(r["download"])

    # --- find on HuggingFace ------------------------------------------------------
    def _mount_hf(self, cell) -> None:
        col = _div(cell, "su-col")
        tasks = "".join(f'<option value="{v}">{label}</option>' for v, label in
                        (("", "Any"), ("comfyui", "Tagged for ComfyUI"),
                         ("text-to-image", "Text-to-image"), ("image-to-image", "Image-to-image")))
        _div(col, "su-searchbar",
             '<i class="mdi mdi-magnify"></i>'
             f'<select id="hfi-task">{tasks}</select>'
             '<input id="hfi-q" type="search" autocomplete="off" '
             'placeholder="Search HuggingFace — Comfy-Org/flux, sdxl vae, wan 2.2, a repo id…">'
             '<button class="su-btn su-primary" id="hfi-go">Search</button>')
        self.listeners.on(by_id("hfi-go"), "click", lambda _e: self._hf_search())
        self.listeners.on(by_id("hfi-q"), "keydown",
                          lambda e: self._hf_search() if e.key == "Enter" else None)

        split = _div(col, "su-split")
        left = _div(split, "su-split-left")
        self.hf_repos = DataTable(DataTableConfig(
            columns=[
                ColumnConfig(id="id", header="Repository", icon_by="icon", width="66%"),
                ColumnConfig(id="dl_text", header="Downloads", sort_by="downloads",
                             align="right", width="20%"),
                ColumnConfig(id="likes", header="Likes", align="right", width="14%"),
            ],
            id_field="id", selection="single", sort_by="downloads", sort_dir="desc",
            empty_text="Search for a model to see image repos.",
        ), container=_div(left, "su-table-host"))
        self.hf_repos.on_select(lambda p: self._hf_pick((p or {}).get("id")))

        right = _div(split, "su-split-right")
        _div(right, "su-status",
             '<span class="su-dim">Pick a repository to see its files.</span>').id = "hfi-repo"
        kinds = "".join(f'<option value="{k}">{v}</option>' for k, v in _KINDS.items())
        _div(right, "su-status",
             f'<label>Save into <select id="hfi-kind" disabled>{kinds}</select></label>'
             '<span class="su-dim" id="hfi-why">Pick a file.</span>')
        self.hftb = Toolbar(ToolbarConfig(label="Files", items=[
            ToolbarButton(id="dl", label="Download", icon="mdi-download", variant="primary",
                          disabled=True),
        ]), container=_div(right, "su-toolbar-host"))
        self.hftb.on_click(lambda p: self._hf_action((p or {}).get("id")))
        self.hf_files = DataTable(DataTableConfig(
            columns=[
                ColumnConfig(id="path", header="File", icon_by="icon", width="54%"),
                ColumnConfig(id="kind_text", header="Goes into", width="26%"),
                ColumnConfig(id="size_text", header="Size", sort_by="size", align="right",
                             width="20%"),
            ],
            id_field="path", selection="single", sort_by="size",
            filterable=True, filter_placeholder="Filter files…",
            empty_text="No files yet.",
            context_actions=[TableAction(id="dl", label="Download", icon="mdi-download")],
        ), container=_div(right, "su-table-host"))
        self.hf_files.on_select(lambda _p: self._hf_sync())
        _wire_filter(self.hf_files, ("path", "kind_text", "size_text"), "No files yet.")
        self.hf_files.on_action(lambda p: self._hf_action((p or {}).get("action"),
                                                          (p or {}).get("id")))

    def _hf_search(self) -> None:
        q = str(by_id("hfi-q").value or "").strip()
        if q:
            spawn(self._hf_run_search(q, str(by_id("hfi-task").value)), "hf image search")

    async def _hf_run_search(self, q: str, task: str) -> None:
        self.hf_repos.set_busy(True)
        r = await ModelsApi().hf_image_search_async(q, task)
        self.hf_repos.set_busy(False)
        if failed(r, "search HuggingFace"):
            return
        self.hf_repos.set_empty_text("Nothing found.")
        self.hf_repos.set_rows([{
            **x,
            "icon": "mdi-lock-outline" if x.get("gated") else "mdi-source-repository",
            "icon_title": "gated — needs HF_TOKEN and accepting the licence" if x.get("gated") else "",
            "dl_text": f"{int(x['downloads']):,}" if x.get("downloads") else "—",
            "likes": x.get("likes") or 0,
        } for x in r.get("results") or []])
        self.hf_files.set_rows([])
        _fresh_filter(self.hf_files, "No files yet.")
        self.hf_repo = ""
        self._hf_sync()

    def _hf_pick(self, repo) -> None:
        if repo and repo != self.hf_repo:
            self.hf_repo = repo
            self.hf_seen = {}
            spawn(self._hf_load_files(repo), "hf image files")

    async def _hf_load_files(self, repo: str) -> None:
        page = "https://huggingface.co/" + "/".join(quote(p) for p in repo.split("/"))
        by_id("hfi-repo").innerHTML = (f'<b>{esc(repo)}</b> {link(page, "model card")} '
                                       '<span class="su-dim">licence, base model and the '
                                       'ComfyUI workflow are on its page</span>')
        self.hf_files.set_rows([])
        _fresh_filter(self.hf_files, "No files yet.")
        self.hf_files.set_busy(True)
        r = await ModelsApi().hf_image_files_async(repo)
        self.hf_files.set_busy(False)
        if repo != self.hf_repo:
            return                                   # a later pick won the race
        if failed(r, f"list {repo}"):
            return
        if r.get("gated"):
            by_id("hfi-repo").innerHTML += (' <span class="su-warn"><i class="mdi mdi-lock-outline">'
                                            '</i> gated — needs HF_TOKEN and the licence accepted '
                                            'on its page</span>')
        rows = []
        for f in r.get("files") or []:
            blocked = f.get("blocked")
            kind = f.get("kind")
            rows.append({
                **f,
                "size_text": fmt_bytes(f.get("size")),
                "kind_text": ("can't use — see note" if blocked else
                              _KINDS.get(kind, kind) + ("" if f.get("sure") else " (guess)")),
                "icon": "mdi-cancel" if blocked else _KIND_ICON.get(kind, "mdi-file-outline"),
                "icon_title": blocked or "",
            })
        self.hf_files.set_rows(rows)
        # Not _fresh_filter: what was typed while the list loaded stays.
        _set_empty(
            self.hf_files,
            "No .safetensors files in this repo." + (" It may be diffusers-only or GGUF."
                                                     if r.get("diffusers") else ""))
        self._hf_sync()

    def _hf_row(self, path=None):
        return self.hf_files.get_row(path) if path else (
            (self.hf_files.get_selected_rows() or [None])[0])

    def _hf_sync(self) -> None:
        row = self._hf_row()
        sel, why = by_id("hfi-kind"), by_id("hfi-why")
        if not row:
            sel.disabled = True
            why.textContent = "Pick a file."
            self.hftb.set_disabled("dl", True)
            return
        if row.get("blocked"):
            sel.disabled = True
            why.textContent = row["blocked"]
        elif row.get("disk_ok") is False:
            sel.disabled = True
            why.textContent = "Not enough free disk for this file."
        else:
            sel.disabled = False
            seen = self.hf_seen.get(row["path"])
            if seen and seen.get("kind"):
                sel.value = seen["kind"]
                why.textContent = f"read from the file: {seen['reason']}"
            else:
                sel.value = row.get("kind") or "checkpoint"
                why.textContent = ("from the repo's folder layout" if row.get("sure") else
                                   "a guess from the file name — check the model card")
                if seen is None:
                    self.hf_seen[row["path"]] = {}          # one look per file
                    why.textContent += " · reading the file's header…"
                    spawn(self._hf_inspect(self.hf_repo, row["path"]), "hf inspect")
        self.hftb.set_disabled("dl", bool(row.get("blocked")) or row.get("disk_ok") is False)

    async def _hf_inspect(self, repo: str, path: str) -> None:
        r = await ModelsApi().hf_image_inspect_async(repo, path)
        if repo != self.hf_repo:
            return
        if not r or not r.get("ok") or not r.get("kind"):
            # Gated without a token, or a layout we don't know: keep the guess, quietly.
            self.hf_seen[path] = {"kind": None, "reason": (r or {}).get("error") or
                                  (r or {}).get("reason") or "unreadable"}
        else:
            self.hf_seen[path] = r
            self.hf_files.set_cell(path, "kind_text", _KINDS.get(r["kind"], r["kind"]))
        cur = self._hf_row()
        if cur and cur["path"] == path:
            self._hf_sync()
            if not self.hf_seen[path].get("kind"):
                by_id("hfi-why").textContent = (
                    "a guess from the file name — couldn't read the file "
                    f"({self.hf_seen[path]['reason']})")

    def _hf_action(self, action, path=None) -> None:
        if action != "dl":
            return
        row = self._hf_row(path)
        if not row or not self.hf_repo:
            return
        if row.get("blocked"):
            toast(row["blocked"], "error")
            return
        if row.get("disk_ok") is False:
            toast("Not enough free disk for that file.", "error")
            return
        # The selected row uses "Save into"; a context-menu row that isn't selected uses
        # what its header said, else its filename guess.
        if not path or path == (self._hf_row() or {}).get("path"):
            kind = str(by_id("hfi-kind").value)
        else:
            kind = (self.hf_seen.get(row["path"]) or {}).get("kind") or row.get("kind") or "checkpoint"
        spawn(self._hf_download(row, kind), "hf image download")

    async def _hf_download(self, row: dict, kind: str) -> None:
        if not await message.confirm(
                f"Download {row['name']} ({fmt_bytes(row.get('size'))}) from {self.hf_repo} "
                f"into ComfyUI's {_KINDS.get(kind, kind)} folder?",
                title="Download model", ok_text="Download"):
            return
        r = await ModelsApi().download_hf_async(self.hf_repo, row["path"], False, kind)
        if failed(r, "start the download"):
            return
        self.app.watch_download(r["download"])
