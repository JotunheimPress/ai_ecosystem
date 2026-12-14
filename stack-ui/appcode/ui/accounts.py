"""Accounts: a new password for a sign-in account (jp-auth, which the frontends use to sign in).

For when someone is locked out of a frontend, Whimsy V2 for one: give the account's name and the new
password twice. jp-auth ends the account's sessions and lifts any sign-in wait, and tells the person at
their next sign-in. Local network only (``lan``, which the server checks again), as adding a token is:
whoever can do this can take over any account. The password goes to the server once and is never sent
back; the boxes are emptied afterwards.

Server side: ``StackApi.accounts|set_password`` → ``stackctl.set_password`` → ``stack password NAME``
(the password on stdin).
"""
from __future__ import annotations

from services.stack_api import StackApi
from ui.common import Listeners, by_id, closest, failed, spawn, toast
from ui.llms import _div

PASSWORD_MIN, PASSWORD_MAX = 10, 256


class AccountsView:
    def __init__(self, app, **_):
        self.app = app
        self.listeners = Listeners()
        self.busy = False

    def mount(self, root) -> None:
        page = _div(root, "su-page")
        _div(page, "su-page-head",
             '<h1>Accounts</h1><span class="su-dim">the sign-in the frontends share (jp-auth)</span>')
        _div(page, "", '<div id="ac-body"><div class="su-card su-skeleton"></div></div>')
        self.listeners.on(root, "click", self._on_click)
        spawn(self._load(), "accounts")

    def unmount(self) -> None:
        self.listeners.clear()

    async def _load(self) -> None:
        r = await StackApi().accounts_async()
        box = by_id("ac-body")
        if not box:
            return
        if failed(r, "open Accounts") or not r.get("lan"):
            box.innerHTML = (
                '<div class="su-panel"><p class="su-dim"><i class="mdi mdi-lock-outline"></i> '
                'Setting a password works only from your local network: open the dashboard by the '
                'stack machine\'s address or local name, or use <code>stack password &lt;name&gt;</code> '
                'in a terminal there.</p></div>')
            return
        box.innerHTML = (
            '<div class="su-panel"><div class="su-panel-head"><h2>Set a new password</h2></div>'
            '<form class="su-searchbar su-url-bar" id="ac-form" autocomplete="off" onsubmit="return false">'
            '<input type="text" id="ac-name" spellcheck="false" autocomplete="username" maxlength="64" '
            'value="admin" placeholder="account name">'
            f'<input type="password" id="ac-pw" autocomplete="new-password" minlength="{PASSWORD_MIN}" '
            f'maxlength="{PASSWORD_MAX}" placeholder="new password">'
            f'<input type="password" id="ac-pw2" autocomplete="new-password" maxlength="{PASSWORD_MAX}" '
            'placeholder="again">'
            '<button type="button" class="su-btn su-primary" id="ac-save">'
            '<i class="mdi mdi-lock-reset"></i>Set password</button></form>'
            f'<p class="su-dim">For when someone can\'t sign in to a frontend. {PASSWORD_MIN}–{PASSWORD_MAX} '
            'characters. The account is signed out everywhere and told at its next sign-in that its '
            'password was reset. The name is the one you sign in with (the first account is usually '
            '<b>admin</b>).</p>'
            '<p class="su-dim" id="ac-result"></p></div>')
        self.listeners.on(by_id("ac-pw2"), "keydown",
                          lambda e: spawn(self._save(), "set password") if e.key == "Enter" else None)

    def _on_click(self, ev) -> None:
        btn = closest(ev, "button")
        if btn and not btn.disabled and btn.id == "ac-save":
            spawn(self._save(), "set password")

    async def _save(self) -> None:
        if self.busy:
            return
        name_box, pw, pw2 = by_id("ac-name"), by_id("ac-pw"), by_id("ac-pw2")
        if not (name_box and pw and pw2):
            return
        name = str(name_box.value or "").strip()
        first, again = str(pw.value or ""), str(pw2.value or "")
        if not name:
            toast("Give the account's name.", "warning")
            return
        if not PASSWORD_MIN <= len(first) <= PASSWORD_MAX:
            toast(f"A password is {PASSWORD_MIN}–{PASSWORD_MAX} characters.", "warning")
            return
        if first != again:
            toast("The two passwords differ: nothing changed.", "warning")
            return
        self.busy = True
        btn = by_id("ac-save")
        if btn:
            btn.disabled = True
        try:
            r = await StackApi().set_password_async(name, first)
        finally:
            self.busy = False
            if btn:
                btn.disabled = False
        if failed(r, f"set the password of {name}"):
            return
        pw.value = ""
        pw2.value = ""
        out = by_id("ac-result")
        if out:
            out.textContent = f"{name} can sign in with the new password now."
        toast(f"New password set for {name}.", "success")
