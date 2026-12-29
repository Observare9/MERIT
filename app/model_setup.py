"""Session-only MERIT setup. No config files, command-line keys or remote probes."""
from contextlib import contextmanager
import errno
import os
import re
import threading

import consult
import desktop

_NAMES = {"openai": "OpenAI", "anthropic": "Anthropic", "gemini": "Gemini",
          "claude": "Claude Code", "chatgpt": "ChatGPT", "agy": "Antigravity", "codex": "Codex"}
_HINTS = {"openai": "gpt-6.3-astra, gpt-5.4-mini", "anthropic": "claude-sonnet-5-6",
          "gemini": "gemini-4-neon", "claude": "claude-opus-5-6, claude-sonnet-5-6"}
_FIELDS = {f"MERIT_{p.upper()}_MODEL" for p in _NAMES} | {
    f"{p.upper()}_API_KEY" for p in consult._CLOUD}


def settings(rows):
    """Map form entries to a strict allowlist. Validation never returns entered values in errors."""
    result = {}
    keys = [key.strip() for _, key in rows.values() if key.strip()]
    for kind, label in _NAMES.items():
        models, key = (value.strip() for value in rows.get(kind, ("", "")))
        if not models and not key:
            continue
        if not models:
            raise ValueError(f"Enter a model ID for {label} or clear its key.")
        ids = list(dict.fromkeys(value.strip() for value in models.split(",")))
        if len(ids) > 32 or any(not consult._MODEL.fullmatch(m) for m in ids):
            raise ValueError(f"Check the comma-separated model IDs for {label}. Use up to 32 bare IDs.")
        try:
            for model in ids:
                consult.check_text(model)
                if model.startswith(("sk-", "AIza")) or any(k in model for k in keys):
                    raise ValueError
        except ValueError:
            raise ValueError(f"Keep credentials out of the {label} model ID field.") from None
        if kind in ("chatgpt", "agy", "codex"):
            if key:
                raise ValueError("This connection uses its own sign-in.")
            import connections
            connections.plan_specs(kind, ids)
        elif kind == "claude":
            if key:
                raise ValueError("Claude Code uses its local sign-in.")
            if not consult.claude_path():
                raise ValueError("Claude Code native launcher missing. Clear that row or install it first.")
        else:
            if not re.fullmatch(r"[!-~]{8,1024}", key):
                raise ValueError(f"Enter a valid {label} key or clear its model IDs.")
            result[f"{kind.upper()}_API_KEY"] = key
        result[f"MERIT_{kind.upper()}_MODEL"] = ",".join(ids)
    return result


@contextmanager
def _session(values):
    """The launcher owns this process. Child adapters use explicit environment allowlists."""
    if set(values) - _FIELDS:
        raise ValueError("Unexpected setting.")
    inherited = {k: os.environ[k] for k in _FIELDS if k in os.environ}
    try:
        for key in _FIELDS:
            os.environ.pop(key, None)
        yield
    finally:
        for key in _FIELDS:
            os.environ.pop(key, None)
        os.environ.update(inherited)


def _session_server():
    """Bind our own loopback socket. Never send settings to an existing listener."""
    port = desktop.DEFAULT_PORT
    if desktop._listening(port):
        port = desktop.SECONDARY_PORT
    if not desktop._listening(port):
        try:
            return desktop.workspace_app.server(desktop.DATABASE, port)
        except OSError as exc:
            # Another launcher can win the race between the probe and bind.
            if exc.errno != errno.EADDRINUSE and getattr(exc, "winerror", None) != 10048:
                if exc.errno != errno.EACCES or not desktop._listening(port):
                    raise
    return desktop.workspace_app.server(desktop.DATABASE, 0)


def launch(values):
    """Always use a fresh session. Credentials stay in the owning process."""
    with _session(values):
        try:
            server = _session_server()
        except OSError:
            raise desktop.LaunchError(
                "Unable to open a private local session. Check folder access and local networking."
            ) from None
        with server:
            server.desktop = True
            server.daemon_threads = False
            # Discover locally, then remove even pre-existing provider credentials
            # before the OS can launch a browser. The bound socket queues requests.
            os.environ.update(values)
            try:
                import connections
                providers = consult.discover("MERIT_CLAUDE_MODEL" in values, True, isolated=True)
                for kind, label in _NAMES.items():
                    if f"MERIT_{kind.upper()}_MODEL" not in values:
                        continue
                    if kind in ("chatgpt", "agy", "codex"):
                        models = values[f"MERIT_{kind.upper()}_MODEL"].split(",")
                        providers.update(connections.plan_specs(kind, models))
                        continue
                    expected = consult._configured(kind)
                    if not expected or not set(expected).issubset(providers):
                        raise desktop.LaunchError(f"{label} could not be configured. Check the model IDs.")
                connections.attach(server, providers, allow_api=any(
                    f"{k.upper()}_API_KEY" in values for k in consult._CLOUD))
            finally:
                for key in _FIELDS:
                    os.environ.pop(key, None)
            desktop._open(server.server_port)
            os.environ.update(values)
            worker = threading.Thread(target=server.serve_forever, args=(.1,), name="MERIT")
            worker.start()
            try:
                while worker.is_alive():
                    server.recovery.tick()
                    worker.join(.4)
            finally:
                server.shutdown()
                worker.join()


def _form():
    """Build a session without persisting model preferences or API keys."""
    from queue import SimpleQueue, Empty
    import tkinter as tk
    from tkinter import messagebox
    import antigravity
    import chatgpt_plan
    import codex_agent

    bg, ink, muted, accent = "#f2f5f9", "#182238", "#56637a", "#344eca"
    green, warning, error = "#106954", "#855225", "#a13043"
    regular, bold, small = ("Segoe UI", 10), ("Segoe UI", 10, "bold"), ("Segoe UI", 9)
    root = tk.Tk()
    root.withdraw()
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MERIT.Desktop.Connections")
            root.iconbitmap(str(desktop.Path(__file__).resolve().parent/"web"/"merit.ico"))
        else:
            root.merit_icon = tk.PhotoImage(file=str(desktop.Path(__file__).resolve().parent/"web"/"icon192.png"))
            root.iconphoto(True, root.merit_icon)
    except (OSError, AttributeError, tk.TclError):
        pass
    root.title("MERIT  ·  Model connections")
    root.configure(bg=bg)
    root.resizable(True, True)
    # Keep the actions visible, including with a high-DPI display and the API panel open.
    footer = tk.Frame(root, bg=bg, padx=18, pady=8)
    footer.pack(side="bottom", fill="x")
    view = tk.Frame(root, bg=bg)
    view.pack(fill="both", expand=True)
    canvas = tk.Canvas(view, bg=bg, highlightthickness=0, width=1, height=1)
    scroll = tk.Scrollbar(view, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=scroll.set)
    canvas.pack(side="left", fill="both", expand=True)
    pane = tk.Frame(canvas, bg=bg, padx=18, pady=10)
    window = canvas.create_window(0, 0, window=pane, anchor="nw")
    canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window, width=e.width))
    values, busy = None, False
    responses = SimpleQueue()

    def label(parent, text, color=ink, font=regular):
        return tk.Label(parent, text=text, bg=parent.cget("bg"), fg=color, font=font,
                        anchor="w", justify="left", padx=0, pady=1)

    def button(parent, title, action, primary=False):
        tint = accent if primary else "#e9edfa"
        return tk.Button(parent, text=title, command=action, font=bold if primary else small,
                         bg=tint, fg="white" if primary else "#263f96", relief="flat", bd=0,
                         cursor="hand2", padx=12, pady=5, activeforeground="white",
                         activebackground="#3348aa")

    def check(parent, name, variable, action=None):
        return tk.Checkbutton(parent, text=name, variable=variable, command=action, fg=ink,
                              bg=parent.cget("bg"), activebackground=parent.cget("bg"),
                              font=bold, selectcolor="white", padx=2, pady=0, anchor="w")

    def field(parent, private=False):
        entry = tk.Entry(parent, bg="#f9faff", fg=ink, insertbackground=ink, relief="flat",
                         font=regular, exportselection=False, width=19 if private else 31,
                         highlightthickness=1, highlightcolor=accent, highlightbackground="#d1d7e8",
                         disabledbackground="#f4f6f9", disabledforeground=muted,
                         show="•" if private else "")
        if private:
            for event in ("<<Copy>>", "<<Cut>>"):
                entry.bind(event, lambda _event: "break")
        return entry

    def enabled(widget, active):
        widget.configure(state="normal" if active else "disabled")

    def measure():
        root.update_idletasks()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        content, bottom = int(pane.winfo_reqheight()), int(footer.winfo_reqheight())
        maximum = max(280, sh - 110)
        h = min(content + bottom, maximum)
        w = min(sw - 32, max(int(footer.winfo_reqwidth()), int(pane.winfo_reqwidth()) + 22))
        canvas.configure(scrollregion=(0, 0, w, content))
        if content + bottom > h:
            scroll.pack(side="right", fill="y")
        else:
            scroll.pack_forget()
            canvas.yview_moveto(0)
        root.minsize(w, h)
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h - 82) // 2)
        root.geometry(f"{w}x{h}+{x}+{y}")

    def reveal(event):
        if not str(event.widget).startswith(str(pane) + "."):
            return
        top = event.widget.winfo_rooty() - canvas.winfo_rooty()
        bottom = top + event.widget.winfo_height()
        if top < 0 or bottom > canvas.winfo_height():
            offset = canvas.canvasy(0) + top - 12
            canvas.yview_moveto(max(0, offset) / max(1, pane.winfo_reqheight()))

    root.bind("<FocusIn>", reveal)
    root.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))

    def panel():
        return tk.Frame(pane, bg="white", padx=12, pady=10, highlightthickness=1,
                        highlightbackground="#dce2ed")

    label(pane, "MERIT   /   Choose your models", font=("Segoe UI", 16, "bold")).pack(anchor="w")
    label(pane, "All connections are optional. Separate model IDs with commas.", muted).pack(
        anchor="w", pady=(0, 10))
    if desktop._listening(desktop.DEFAULT_PORT):
        label(pane, "Another service is open. These choices apply to the new MERIT tab.", accent, small).pack(
            anchor="w", pady=(0, 8))

    plans = panel()
    plans.pack(fill="x")
    plans.columnconfigure(1, weight=1)
    chat = tk.BooleanVar(master=root, value=False)
    chat_box = check(plans, "ChatGPT", chat, lambda: enabled(chat_ids, chat.get()))
    chat_box.grid(row=0, column=0, sticky="w", padx=(0, 12))
    chat_status = label(plans, "", muted, small)
    chat_status.grid(row=0, column=1, sticky="w", padx=(0, 8))
    chat_ids = field(plans)
    chat_ids.grid(row=1, column=1, columnspan=2, sticky="ew", ipady=4, pady=(4, 6))
    label(plans, "Model IDs", muted, small).grid(row=1, column=0, sticky="w", padx=(6, 16))

    def profile():
        try:
            return bool(chatgpt_plan.connected())
        except Exception:
            return False

    def show_account(saved):
        enabled(chat_ids, True)
        chat_ids.delete(0, "end")
        models = []
        if saved:
            try:
                models = list(chatgpt_plan.models())[:32]
            except Exception:
                pass
        if models:
            chat_ids.insert(0, ",".join(models))
        chat.set(bool(models))
        enabled(chat_ids, bool(models))
        enabled(chat_box, saved)
        chat_status.configure(text=("Saved profile" if models else "No saved model IDs")
                              if saved else "Optional browser sign-in",
                              fg=green if models else muted)
        if saved:
            forget.grid()
        else:
            forget.grid_remove()

    def finish_account_action():
        nonlocal busy
        try:
            connect, success = responses.get_nowait()
        except Empty:
            root.after(150, finish_account_action)
            return
        busy = False
        saved = profile()
        show_account(saved)
        for widget in (sign_in, forget, submit_btn):
            enabled(widget, True)
        if not connect:
            if saved:
                message.configure(text="Could not disconnect. Please try again.")
            elif not success:
                message.configure(text="Remote sign-out is unconfirmed. Check MERIT in ChatGPT settings.")
        elif not success or not saved:
            message.configure(text="Sign-in did not finish. Retry or continue without ChatGPT.")
        elif not chat.get():
            message.configure(text="No eligible model IDs were found. Check your ChatGPT plan.")
        measure()

    def account_action(connect=True):
        nonlocal busy
        if busy:
            return
        busy = True
        message.configure(text="")
        chat_status.configure(text="Check your browser…" if connect else "Disconnecting…", fg=accent)
        for widget in (sign_in, forget, submit_btn, chat_box, chat_ids):
            enabled(widget, False)

        def authenticate():
            try:
                action = chatgpt_plan.login if connect else chatgpt_plan.disconnect
                ok = action() is not False
            except Exception:
                ok = False
            responses.put((connect, ok))

        threading.Thread(target=authenticate, name="MERIT account", daemon=True).start()
        root.after(150, finish_account_action)

    def disconnect():
        if busy or not messagebox.askyesno(
                "Disconnect ChatGPT?",
                "Remove the saved connection and revoke MERIT’s ChatGPT access?\n"
                "You will need to sign in again to reconnect.", parent=root, default="no"):
            return
        account_action(False)

    tools = tk.Frame(plans, bg="white")
    tools.grid(row=0, column=2, sticky="e")
    sign_in = button(tools, "Continue with ChatGPT", account_action, True)
    sign_in.grid(row=0, column=0, sticky="e")
    forget = button(tools, "Disconnect", disconnect)
    forget.grid(row=0, column=1, padx=(6, 0))
    show_account(profile())

    tk.Frame(plans, bg="#e4e8ef", height=1).grid(row=2, column=0, columnspan=3, sticky="ew", pady=6)
    native = bool(consult.claude_path())
    claude = tk.BooleanVar(master=root, value=native)
    claude_box = check(plans, "Claude Code", claude, lambda: enabled(claude_ids, claude.get()))
    claude_box.grid(row=3, column=0, sticky="w", padx=(0, 12))
    enabled(claude_box, native)
    claude_ids = None
    if native:
        claude_ids = field(plans)
        claude_ids.insert(0, "claude-opus-5-6,claude-sonnet-5-6")
        claude_ids.grid(row=3, column=1, columnspan=2, sticky="ew", ipady=4)
        label(plans, "Uses the local Claude Code sign-in. Clear IDs to disable.", muted, small).grid(
            row=4, column=1, columnspan=2, sticky="w", pady=(2, 0))
    else:
        label(plans, "Native launcher unavailable", muted, small).grid(
            row=3, column=1, columnspan=2, sticky="w")

    codex = tk.BooleanVar(master=root, value=False)
    try:
        codex_available = bool(codex_agent.path())
    except Exception:
        codex_available = False
    tk.Frame(plans, bg="#e4e8ef", height=1).grid(row=5, column=0, columnspan=3, sticky="ew", pady=6)
    codex_box = check(plans, "Codex", codex)
    codex_box.grid(row=6, column=0, sticky="w")
    enabled(codex_box, codex_available)
    codex_note = ("Read-only, ephemeral agent. Codex checks your ChatGPT sign-in on send."
                  if codex_available else "Reviewed Codex CLI unavailable.")
    label(plans, codex_note, muted, small).grid(row=6, column=1, columnspan=2, sticky="w")

    agent = tk.BooleanVar(master=root, value=False)
    try:
        installed = bool(antigravity.path())
        agy_status = antigravity.status()
    except Exception:
        installed, agy_status = False, "Unavailable"
    tk.Frame(plans, bg="#e4e8ef", height=1).grid(row=7, column=0, columnspan=3, sticky="ew", pady=6)
    agy_box = check(plans, "Antigravity", agent)
    agy_box.grid(row=8, column=0, sticky="w")
    enabled(agy_box, installed)
    label(plans, agy_status.split(". ")[0], muted, small).grid(
        row=8, column=1, columnspan=2, sticky="w")
    label(plans, "Default model. Existing permissions, tools and hooks may apply.\n"
          "Prompts and replies may be saved in Antigravity history.", warning, small).grid(
              row=9, column=1, columnspan=2, sticky="w", pady=(2, 0))

    apis = panel()
    api_on = tk.BooleanVar(master=root, value=False)
    fields = {}
    apis.columnconfigure(1, weight=3)
    apis.columnconfigure(2, weight=2)
    for j, title in enumerate(("Provider", "Model IDs", "API key")):
        label(apis, title, muted, small).grid(row=0, column=j, sticky="w")
    for i, kind in enumerate(("openai", "anthropic", "gemini"), start=1):
        label(apis, _NAMES[kind], font=bold).grid(row=i, column=0, sticky="w", padx=(0, 16))
        model, key = field(apis), field(apis, True)
        model.grid(row=i, column=1, sticky="ew", ipady=3, pady=2, padx=(0, 8))
        key.grid(row=i, column=2, sticky="ew", ipady=3, pady=2)
        fields[kind] = model, key
    label(apis, "API calls can incur charges. Keys stay in memory for this session.", warning, small).grid(
        row=4, column=0, columnspan=3, sticky="w", pady=(3, 0))

    def toggle_api():
        if api_on.get():
            apis.pack(fill="x")
        else:
            apis.pack_forget()
            for _, key in fields.values():
                key.delete(0, "end")
        measure()
        if api_on.get():
            root.update_idletasks()
            canvas.yview_moveto(1)
            fields["openai"][0].focus_set()

    check(pane, "Enable separately billed API connections", api_on, toggle_api).pack(
        anchor="w", pady=(10, 5))
    message = label(footer, "", error, small)
    message.pack(anchor="w", pady=(0, 3))
    actions = tk.Frame(footer, bg=bg)
    actions.pack(fill="x")

    def cancel():
        for model, key in fields.values():
            key.delete(0, "end")
            model.delete(0, "end")
        root.destroy()

    def submit():
        nonlocal values
        if busy:
            return
        rows = {
            "chatgpt": (chat_ids.get().strip() if chat.get() else "", ""),
            "claude": (claude_ids.get().strip() if native and claude.get() else "", ""),
            "agy": ("default" if installed and agent.get() else "", ""),
            "codex": ("default" if codex_available and codex.get() else "", ""),
        }
        if chat.get() and not rows["chatgpt"][0]:
            message.configure(text="Enter an eligible ChatGPT model ID or uncheck ChatGPT.")
            return
        if api_on.get():
            rows.update({k: (m.get(), p.get()) for k, (m, p) in fields.items()})
        try:
            values = settings(rows)
        except ValueError:
            message.configure(text="Check model IDs, saved sign-ins and any enabled API fields.")
            return
        cancel()

    root.report_callback_exception = lambda *_: message.configure(text="Check the fields and try again.")
    root.protocol("WM_DELETE_WINDOW", cancel)
    root.bind("<Escape>", lambda _e: cancel())
    submit_btn = button(actions, "Open MERIT", submit, True)
    submit_btn.pack(side="right")
    button(actions, "Cancel", cancel).pack(side="right", padx=(0, 8))
    label(actions, "Local models are detected when MERIT opens.", muted, small).pack(side="left")
    measure()
    root.deiconify()
    root.mainloop()
    return values


def main():
    import hermes_link
    hermes_link.take_from_env()
    values = None
    try:
        values = _form()
        if values is not None:
            launch(values)
        return 0
    except desktop.LaunchError as exc:
        desktop.alert(str(exc))
    except ImportError:
        desktop.alert("Install Python 3.11 or newer with Tcl/Tk to use model setup.")
    except Exception:
        desktop.alert("Model setup could not start. Check the MERIT folder and desktop session.")
    finally:
        if values is not None:
            values.clear()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
