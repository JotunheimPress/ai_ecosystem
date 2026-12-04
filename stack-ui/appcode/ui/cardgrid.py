"""The backend cards in a gridstack grid: drag a card by its title, fold it to its title.

Gridstack (MIT, vendored in ``static/vendor/gridstack/``, see its VERSION file) places the cards.
pytincture's CSP allows scripts only from this origin, so it is served from ``/static``, never
a CDN. Heights follow the content: nobody resizes a card by hand, and a card that grows a banner
or folds to its title takes the room it needs. This module sizes them (once a card is placed, when
its content changes, when the grid's width changes), not gridstack's ``sizeToContent``, which measures a new
card before its width applies.

Cards can be moved and folded but never removed: there is no close button, and a backend the
stack reports always gets its card back. A card that ``stack status`` stops listing goes away
on its own, as before.

Where each card sits and which are folded is a per-browser choice kept in localStorage, like the
theme, guarded the same way. On a narrow screen (a phone) the cards stack in one column in the
saved order and can't be moved there; back at full width each returns to its place.

If gridstack can't be loaded the cards are shown in the plain CSS grid, without moving or
folding, so the page still works.
"""
from __future__ import annotations

import asyncio
import json

import js
from pyodide.ffi import create_proxy, to_js

from ui.common import esc, spawn

SCRIPT = "/static/vendor/gridstack/gridstack-all.js?v=14.1.1"
STYLE = "/static/vendor/gridstack/gridstack.min.css?v=14.1.1"
COLUMNS = 12
NARROW_PX = 760           # below this width the grid is one column
LOAD_TIMEOUT_S = 10


def _load_assets() -> None:
    doc = js.document
    if not doc.getElementById("su-gridstack-css"):
        link = doc.createElement("link")
        link.id, link.rel, link.href = "su-gridstack-css", "stylesheet", STYLE
        doc.head.appendChild(link)
    if not doc.getElementById("su-gridstack-js"):
        script = doc.createElement("script")
        script.id, script.src = "su-gridstack-js", SCRIPT
        doc.head.appendChild(script)


def _read(key: str) -> dict:
    try:
        raw = js.window.localStorage.getItem(key)
        data = json.loads(str(raw)) if raw else {}
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 - storage blocked, or a value from an older page
        return {}


def _write(key: str, data: dict) -> None:
    try:
        js.window.localStorage.setItem(key, json.dumps(data))
    except Exception:  # noqa: BLE001
        pass


class CardGrid:
    """Cards keyed by name in one grid. ``sync([(name, html, width), …])`` on every render."""

    def __init__(self, el, key: str) -> None:
        self.el = el
        self.key = key
        self.grid = None
        self.failed = False
        self.items: dict = {}           # name -> grid-stack-item element
        self.html: dict[str, str] = {}  # name -> the card markup last put in it
        self.cards: list = []
        self.layout: dict = {}          # name -> [x, y, w] at full width
        self.folded: set[str] = set()
        self._change = None
        self._mq = None
        self._width = None
        self._resized = None
        self._observer = None
        self._seen_width = -1
        self._sized: set[str] = set()
        saved = _read(key)
        if isinstance(saved.get("layout"), dict):
            self.layout = {str(k): v for k, v in saved["layout"].items()
                           if isinstance(v, list) and len(v) == 3}
        if isinstance(saved.get("folded"), list):
            self.folded = {str(n) for n in saved["folded"]}
        spawn(self._start(), "card grid")

    # --- lifecycle --------------------------------------------------------------
    async def _start(self) -> None:
        _load_assets()
        # Both the script and its stylesheet: cards measured before gridstack's CSS applies
        # are laid out as plain blocks, and get heights for the wrong width.
        for _ in range(int(LOAD_TIMEOUT_S / 0.05)):
            css = js.document.getElementById("su-gridstack-css")
            if getattr(js, "GridStack", None) and css and css.sheet:
                break
            await asyncio.sleep(0.05)
        else:
            js.console.warn("[stackui] gridstack did not load; the cards stay in a plain grid")
            self.failed = True
            self._plain()
            return
        if not self.el or not self.el.isConnected:
            return                      # the screen was left while loading
        self.el.innerHTML = ""
        self.el.classList.remove("su-grid", "su-grid-3")
        self.el.classList.add("grid-stack")
        opts = {
            "column": COLUMNS, "cellHeight": 8, "margin": 7, "float": False,
            # Sized here, not by gridstack's sizeToContent: that measures a new card before its
            # width applies (Hermes came out 319 rows tall and was pushed below the rest).
            "disableResize": True, "animate": True,
            "handle": ".su-card-head", "draggable": {"cancel": "button, a, input, select"},
        }
        self.grid = js.GridStack.init(to_js(opts, dict_converter=js.Object.fromEntries), self.el)
        self._change = create_proxy(self._on_change)
        self.grid.on("dragstop", self._change)
        # One column on a narrow screen, in the saved order, without moving; back at full width
        # every card returns to its saved place. Done here rather than with gridstack's
        # columnOpts, whose way back to 12 columns doesn't restore cards whose height changed.
        self._mq = js.window.matchMedia(f"(max-width: {NARROW_PX}px)")
        self._width = create_proxy(lambda *_: self._fit_width())
        self._mq.addEventListener("change", self._width)
        # Any change of the grid's width re-measures every card: the page settling after the
        # first render, a window resize, the sidebar folding. Height changes are ignored.
        self._resized = create_proxy(self._on_resize)
        self._observer = js.ResizeObserver.new(self._resized)
        self._observer.observe(self.el)
        self._apply()
        self._fit_width()

    def destroy(self) -> None:
        if self._mq and self._width:
            self._mq.removeEventListener("change", self._width)
            self._width.destroy()
            self._mq = self._width = None
        if self._observer:
            self._observer.disconnect()
            self._observer = None
        if self._resized:
            self._resized.destroy()
            self._resized = None
        if self.grid:
            try:
                self.grid.off("dragstop")
                self.grid.destroy(False)
            except Exception:  # noqa: BLE001
                pass
            self.grid = None
        if self._change:
            self._change.destroy()
            self._change = None
        self.items, self.html = {}, {}

    # --- rendering --------------------------------------------------------------
    def sync(self, cards: list) -> None:
        """Show these cards (name, html, default width); keeps each one's place and fold."""
        self.cards = cards
        if self.grid:
            self._apply()
        elif self.failed:
            self._plain()

    def _plain(self) -> None:
        if self.el and self.el.isConnected:
            self.el.classList.add("su-grid", "su-grid-3")
            self.el.innerHTML = "".join(
                f'<div class="su-gs-plain" style="grid-column: {"1 / -1" if w >= COLUMNS else "auto"}">'
                f'{h}</div>' for _n, h, w in self.cards)

    def _narrow(self) -> bool:
        return bool(self._mq and self._mq.matches)

    def _fit_width(self) -> None:
        if not self.grid:
            return
        if self._narrow():
            self.grid.enableMove(False)
            self.grid.column(1, "list")
        else:
            self.grid.column(COLUMNS, "none")
            self.grid.enableMove(True)
        self._restore()
        spawn(self._after_animation(), "card sizes")

    async def _after_animation(self) -> None:
        """Measured again once gridstack's width animation has ended (cards measured mid-way
        are a few rows short)."""
        await asyncio.sleep(0.45)
        self._restore()

    def _on_resize(self, *_args) -> None:
        width = round(float(self.el.getBoundingClientRect().width))
        if width != self._seen_width:
            self._seen_width = width
            self._size_all()

    def _size_all(self) -> None:
        """Every card's height to its content, at the width it has now."""
        if self.grid:
            for item in self.items.values():
                self.grid.resizeToContent(item)

    def _default_places(self) -> dict:
        """Full-width cards each on their own row, the rest three to a row, in the given order.
        With a saved layout, a card it doesn't name (a backend installed since) goes after it."""
        places, x, y = {}, 0, 100 if self.layout else 0
        for name, _h, width in self.cards:
            width = min(int(width), COLUMNS)
            if x + width > COLUMNS:
                x, y = 0, y + 1
            places[name] = [x, y * 100, width]   # rows far apart; gridstack closes the gaps
            x += width
        return places

    def _place_all(self) -> None:
        """Every card to its saved place (else its default), top to bottom, with gridstack's
        load(): moving them one by one lets each shove the others out of order."""
        default = self._default_places()
        places = []
        for name, item in self.items.items():
            x, y, w = self.layout.get(name) or default.get(name) or [0, 10_000, 4]
            node = item.gridstackNode
            h = int(node.h) if node and node.h else 1    # load() without h resets it to 1
            places.append({"id": name, "x": int(x), "y": int(y), "w": int(w), "h": h})
        places.sort(key=lambda n: (n["y"], n["x"]))
        self.grid.load(to_js(places, dict_converter=js.Object.fromEntries), False)

    def _restore(self) -> None:
        """At full width: place, measure at the width each card now has, place again (the
        saved rows were taken with these heights, so the second pass lands exactly)."""
        if not self.grid:
            return
        if self._narrow():
            self._size_all()
            return
        self._place_all()
        self._size_all()
        self._place_all()

    def _apply(self) -> None:
        grid = self.grid
        wanted = [n for n, _h, _w in self.cards]
        for name in [n for n in self.items if n not in wanted]:
            grid.removeWidget(self.items.pop(name), True)
            self.html.pop(name, None)
        default = self._default_places()
        changed = []
        for name, card_html, width in self.cards:
            item = self.items.get(name)
            if item is None:
                # Sized below, once every new card has its place and width.
                self.items[name] = item = self._new_item(name, card_html, width, default.get(name))
                changed.append(item)
            elif self.html.get(name) != card_html:
                self.html[name] = card_html
                self._fill(name, item)
                changed.append(item)
        for item in changed:
            grid.resizeToContent(item)
        if len(changed) and any(n not in self._sized for n in self.items):
            spawn(self._settle(), "card sizes")

    async def _settle(self) -> None:
        """New cards measured again once the page has laid out: a first measurement can be
        taken before it has (Hermes, whose markup rarely changes, kept a 2,500 px height)."""
        for delay in (0.05, 0.4):
            await asyncio.sleep(delay)
            self._restore()
        self._sized.update(self.items)

    def _fill(self, name: str, item) -> None:
        content = item.querySelector(".grid-stack-item-content")
        content.innerHTML = self.html.get(name, "")
        self._decorate(name, content)

    def _new_item(self, name: str, card_html: str, width: int, default: list | None):
        """The item with its card already in it, so gridstack never measures an empty one."""
        item = js.document.createElement("div")
        item.className = "grid-stack-item"
        item.setAttribute("gs-id", name)
        item.innerHTML = '<div class="grid-stack-item-content"></div>'
        if name in self.folded:
            item.classList.add("su-folded")
        self.html[name] = card_html
        self._fill(name, item)
        # The place goes on the element before gridstack sees it: given as makeWidget options
        # it is applied after a first sizing at one column's width (a 300-row-tall Hermes).
        place = None if self._narrow() else (self.layout.get(name) or default)
        if place:
            for attr_name, value in zip(("gs-x", "gs-y", "gs-w"), place):
                item.setAttribute(attr_name, str(int(value)))
        else:
            item.setAttribute("gs-w", str(1 if self._narrow() else int(width)))
            item.setAttribute("gs-auto-position", "true")
        self.el.appendChild(item)
        self.grid.makeWidget(item)
        return item

    def _decorate(self, name: str, content) -> None:
        """The fold button, at the end of the card's head. Never a remove button."""
        head = content.querySelector(".su-card-head")
        if not head:
            return
        folded = name in self.folded
        label = "Show the card" if folded else "Fold to its title"
        head.insertAdjacentHTML(
            "beforeend",
            f'<button class="su-btn su-ghost su-fold" data-fold="{esc(name)}" '
            f'title="{label}" aria-label="{label}" aria-expanded="{"false" if folded else "true"}">'
            f'<i class="mdi {"mdi-chevron-down" if folded else "mdi-chevron-up"}"></i></button>')

    # --- user actions -----------------------------------------------------------
    def toggle(self, name: str) -> None:
        item = self.items.get(name)
        if not item:
            return
        if name in self.folded:
            self.folded.discard(name)
            item.classList.remove("su-folded")
        else:
            self.folded.add(name)
            item.classList.add("su-folded")
        self._fill(name, item)
        self.grid.resizeToContent(item)
        self._save()

    def reset(self) -> None:
        """Every card back to its default place, unfolded."""
        self.layout, self.folded = {}, set()
        _write(self.key, {})
        if self.grid:
            for name, item in self.items.items():
                item.classList.remove("su-folded")
                self._fill(name, item)
            self._restore()

    def _on_change(self, *_args) -> None:
        if self.grid and int(self.grid.getColumn()) == COLUMNS:
            self.layout = {}
            for name, item in self.items.items():
                node = item.gridstackNode
                if node:
                    self.layout[name] = [int(node.x), int(node.y), int(node.w)]
        self._save()

    def _save(self) -> None:
        _write(self.key, {"layout": self.layout, "folded": sorted(self.folded)})
