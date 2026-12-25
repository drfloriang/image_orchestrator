"""The single application window (Tkinter)."""

import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from . import video
from .convert import TARGETS
from .run import Options, Result, RunError, check_options, default_output, run
from .scan import ScanResult, scan

RED, GREEN, GREY = "#b3261e", "#1b6e3c", "#5f6368"
ACCENT, ACCENT_ACTIVE, DISABLED = "#1a5fb4", "#174f95", "#c4c8cd"


def count(number: int, noun: str) -> str:
    return f"{number} {noun}" + "s" * (number != 1)


class App(ttk.Frame):
    def __init__(self, root: tk.Tk):
        super().__init__(root, padding=20)
        self.root = root
        self.events: queue.Queue = queue.Queue()  # worker threads -> UI thread
        self.scan_id = 0
        self.scan_timer = None
        self.input_ok = False
        self.running = False
        self.worker: threading.Thread | None = None
        self.output_edited = False
        self.last_output: Path | None = None

        self.input_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.prefix_var = tk.StringVar(value="image_")
        self.dedupe_var = tk.BooleanVar(value=True)
        self.convert_var = tk.BooleanVar(value=True)
        self.format_var = tk.StringVar(value="JPEG")
        self.video_var = tk.BooleanVar(value=True)

        self._build()
        self.input_var.trace_add("write", lambda *_: self._input_changed())
        self._refresh()
        self._poll()

    # --- Layout ---------------------------------------------------------------------------------

    def _build(self) -> None:
        self.columnconfigure(1, weight=1)
        self.rowconfigure(7, weight=1)

        ttk.Label(self, text="Input folder").grid(row=0, column=0, sticky="w", pady=4)
        self.input_entry = ttk.Entry(self, textvariable=self.input_var)
        self.input_entry.grid(row=0, column=1, sticky="ew", padx=8)
        ttk.Button(self, text="Browse ...", command=self._browse_input).grid(row=0, column=2)
        self.status = tk.Label(self, anchor="w", justify="left", wraplength=640)
        self.status.grid(row=1, column=1, columnspan=2, sticky="ew", padx=5, pady=(0, 8))

        ttk.Label(self, text="Output folder").grid(row=2, column=0, sticky="w", pady=4)
        output_entry = ttk.Entry(self, textvariable=self.output_var)
        output_entry.grid(row=2, column=1, sticky="ew", padx=8)
        output_entry.bind("<KeyRelease>", self._output_typed)
        ttk.Button(self, text="Browse ...", command=self._browse_output).grid(row=2, column=2)

        ttk.Label(self, text="File name").grid(row=3, column=0, sticky="w", pady=4)
        naming = ttk.Frame(self)
        naming.grid(row=3, column=1, columnspan=2, sticky="w", padx=8)
        ttk.Entry(naming, textvariable=self.prefix_var, width=20).pack(side="left")
        ttk.Label(naming, text="followed by 1, 2, 3 ...", foreground=GREY).pack(side="left", padx=8)

        tasks = ttk.Frame(self)
        tasks.grid(row=4, column=0, columnspan=3, sticky="w", pady=(12, 4))
        ttk.Checkbutton(tasks, text="Remove duplicates", variable=self.dedupe_var).pack(side="left")
        ttk.Checkbutton(
            tasks, text="Convert all images to", variable=self.convert_var, command=self._refresh
        ).pack(side="left", padx=(24, 6))
        self.format_box = ttk.Combobox(
            tasks, textvariable=self.format_var, values=list(TARGETS), width=8, state="readonly"
        )
        self.format_box.pack(side="left")
        ttk.Checkbutton(tasks, text="Convert all videos to MP4", variable=self.video_var).pack(
            side="left", padx=(24, 0)
        )

        self.progress = ttk.Progressbar(self)
        self.progress.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(12, 2))
        self.message = tk.Label(self, anchor="w", justify="left", wraplength=760, fg=GREY)
        self.message.grid(row=6, column=0, columnspan=3, sticky="ew")

        table = ttk.Frame(self)
        table.grid(row=7, column=0, columnspan=3, sticky="nsew", pady=8)
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        columns = {"New name": 110, "Original": 210, "Taken (local time)": 160, "Date from": 150, "Note": 230}
        self.table = ttk.Treeview(table, columns=list(columns), show="headings", height=9)
        for name, width in columns.items():
            self.table.heading(name, text=name, anchor="w")
            self.table.column(name, width=width, anchor="w")
        self.table.tag_configure("warning", foreground=RED)
        self.table.tag_configure("duplicate", foreground=GREY)
        self.table.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(table, command=self.table.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.table.configure(yscrollcommand=scrollbar.set)

        self.open_button = ttk.Button(self, text="Open output folder", command=self._open_output)
        self.open_button.grid(row=8, column=0, columnspan=3, sticky="e")
        self.start_button = tk.Button(
            self,
            text="Convert images and videos",
            command=self._start,
            font=("Segoe UI", 15, "bold"),
            fg="white",
            activeforeground="white",
            activebackground=ACCENT_ACTIVE,
            disabledforeground="white",
            relief="flat",
            pady=10,
        )
        self.start_button.grid(row=9, column=0, columnspan=3, sticky="ew", pady=(10, 0))

    def _refresh(self) -> None:
        ready = self.input_ok and not self.running
        self.start_button.configure(state="normal" if ready else "disabled", bg=ACCENT if ready else DISABLED)
        self.format_box.configure(state="readonly" if self.convert_var.get() else "disabled")
        self.open_button.configure(state="normal" if self.last_output and not self.running else "disabled")

    # --- Paths ----------------------------------------------------------------------------------

    def _browse_input(self) -> None:
        if folder := filedialog.askdirectory(title="Choose the input folder", mustexist=True):
            self.input_var.set(str(Path(folder)))

    def _browse_output(self) -> None:
        if folder := filedialog.askdirectory(title="Choose the output folder"):
            self.output_edited = True
            self.output_var.set(str(Path(folder)))

    def _output_typed(self, _event) -> None:
        self.output_edited = bool(self.output_var.get().strip())

    def _input_folder(self) -> Path | None:
        text = self.input_var.get().strip().strip('"')
        return Path(text) if text else None

    def _input_changed(self) -> None:
        folder = self._input_folder()
        if not self.output_edited:
            self.output_var.set(str(default_output(folder)) if folder and folder.name else "")
        self._schedule_scan(400)  # wait until typing pauses

    def _schedule_scan(self, delay: int) -> None:
        self.scan_id += 1  # makes results of older scans irrelevant
        self.input_ok = False
        self._refresh()
        if self.scan_timer:
            self.after_cancel(self.scan_timer)
        self.scan_timer = self.after(delay, self._start_scan)

    def _start_scan(self) -> None:
        self.scan_timer = None
        folder, scan_id = self._input_folder(), self.scan_id
        if folder is None:
            self.status.configure(text="")
            return
        self.status.configure(text="Checking files ...", fg=GREY)

        def work() -> None:
            try:
                if not folder.is_dir():
                    raise RunError("This folder does not exist.")
                result = scan(folder)
            except (RunError, OSError) as error:
                result = error
            self.events.put(("scanned", scan_id, result))

        threading.Thread(target=work, daemon=True).start()

    def _scanned(self, scan_id: int, result: ScanResult | Exception) -> None:
        if scan_id != self.scan_id:
            return
        if isinstance(result, Exception):
            self.status.configure(text=str(result), fg=RED)
        elif result.invalid:
            names = ", ".join(p.name for p in result.invalid[:8])
            more = f" and {len(result.invalid) - 8} more" if len(result.invalid) > 8 else ""
            self.status.configure(
                text=f"⚠ This folder cannot be used: it contains files that are neither photos nor videos: {names}{more}. "
                "Remove them; the folder is checked again when you return to this window.",
                fg=RED,
            )
        elif not result.ok:
            self.status.configure(text="⚠ This folder contains no photos or videos.", fg=RED)
        else:
            self.input_ok = True
            kinds = [(len(result.images), "image"), (len(result.videos), "video")]
            found = " and ".join(count(n, noun) for n, noun in kinds if n)
            self.status.configure(text=f"✓ {found} found", fg=GREEN)
        self._refresh()

    def window_focused(self, event) -> None:
        """Re-check a refused folder after the user cleaned it up in Explorer."""
        if event.widget is self.root and self._input_folder() and not self.input_ok and not self.running:
            if self.scan_timer is None:
                self._schedule_scan(0)

    # --- Run ------------------------------------------------------------------------------------

    def _read_options(self) -> Options:
        output = self.output_var.get().strip().strip('"')
        if not output:
            raise RunError("Please enter an output folder.")
        return Options(
            input_dir=self._input_folder(),
            output_dir=Path(output).absolute(),
            prefix=self.prefix_var.get(),
            deduplicate=self.dedupe_var.get(),
            target=self.format_var.get() if self.convert_var.get() else None,
            video_target="MP4" if self.video_var.get() else None,
        )

    def _start(self) -> None:
        try:
            options = self._read_options()
            check_options(options)
        except RunError as error:
            messagebox.showwarning("Image Orchestrator", str(error))
            return
        self.running = True
        self.table.delete(*self.table.get_children())
        self._refresh()

        def work() -> None:
            try:
                result = run(options, lambda *args: self.events.put(("progress", *args)))
                self.events.put(("finished", options.output_dir, result))
            except Exception as error:  # shown to the user, whatever it is
                self.events.put(("failed", error))

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def _progress(self, done: float, total: int, text: str) -> None:
        self.progress.configure(maximum=total, value=done)
        self.message.configure(text=text, fg=GREY)

    def _finished(self, output: Path, result: Result) -> None:
        self.running = False
        self.last_output = output
        items = result.added
        for item in items:
            self.table.insert(
                "",
                "end",
                values=(
                    item.output,
                    item.source.name,
                    f"{item.taken.when:%Y-%m-%d %H:%M:%S %z}" if item.taken.reliable else "unknown",
                    item.taken.source.label,
                    item.note,
                ),
                tags=("warning",) if item.note else (),
            )
            for duplicate in item.duplicates:
                self.table.insert(
                    "", "end", values=("-", duplicate.name, "", "", f"duplicate of {item.source.name}"),
                    tags=("duplicate",),
                )  # fmt: skip
        for source, existing in result.skipped:
            self.table.insert(
                "", "end", values=("-", source.name, "", "", f"already there as {existing}"), tags=("duplicate",)
            )
        duplicates = sum(len(i.duplicates) for i in items)
        undated = sum(not i.taken.reliable for i in items)
        failed = sum(i.failed for i in items)
        parts = [f"Done: {count(len(items), 'file')} added, {count(duplicates, 'duplicate')} left out."]
        if result.skipped:
            parts.append(f"{len(result.skipped)} were already in the output folder.")
        if undated:
            parts.append(f"{undated} without a capture date are at the end.")
        if failed:
            parts.append(f"{failed} could not be converted and keep their original format.")
        self.message.configure(text=" ".join(parts), fg=RED if failed else GREEN)
        self._refresh()

    def _failed(self, error: Exception) -> None:
        self.running = False
        self.progress.configure(value=0)
        self.message.configure(text="Stopped.", fg=RED)
        self._schedule_scan(0)
        text = str(error) if isinstance(error, RunError) else f"{type(error).__name__}: {error}"
        messagebox.showerror("Image Orchestrator", text)

    def _open_output(self) -> None:
        if self.last_output and self.last_output.is_dir():
            os.startfile(self.last_output)

    def _poll(self) -> None:
        handlers = {
            "scanned": self._scanned,
            "progress": self._progress,
            "finished": self._finished,
            "failed": self._failed,
        }
        try:
            while True:
                name, *args = self.events.get_nowait()
                handlers[name](*args)
        except queue.Empty:
            pass
        self.after(50, self._poll)


def create_window() -> tuple[tk.Tk, App]:
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on scaled displays
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    root.title("Image Orchestrator")
    scale = root.winfo_fpixels("1i") / 96
    root.geometry(f"{int(920 * scale)}x{int(680 * scale)}")
    root.minsize(int(720 * scale), int(560 * scale))
    ttk.Style(root).configure("Treeview", rowheight=int(22 * scale))
    app = App(root)
    app.pack(fill="both", expand=True)
    root.bind("<FocusIn>", app.window_focused)
    return root, app


def main() -> None:
    root, app = create_window()
    root.mainloop()
    # Closed during a run: stop FFmpeg and let the run remove its unfinished files.
    video.stop_all()
    if app.worker:
        app.worker.join()
