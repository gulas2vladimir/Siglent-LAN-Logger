"""Offline viewer for recordings written by the Siglent LAN Logger."""

import bisect
import csv
import math
import statistics
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

CHANNELS = range(1, 5)
METRICS = ("Vpp", "RMS")
COLORS = ("#8b6200", "#007c9b", "#a52b83", "#22783a")
COMPARISON_COLORS = ("#d5a74a", "#56b9d0", "#db80bf", "#6db986")


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) and 0 <= result < 1e10 else math.nan
    except (TypeError, ValueError):
        return math.nan


@dataclass
class Recording:
    path: Path
    times: list
    values: dict
    drops: dict | None
    summaries: dict

    @classmethod
    def load(cls, filename):
        path = Path(filename)
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            headers = reader.fieldnames or []
            columns = {
                (channel, metric): f"CH{channel}_{metric}_V"
                for channel in CHANNELS for metric in METRICS
                if f"CH{channel}_{metric}_V" in headers
            }
            if "elapsed_s" not in headers or not columns:
                raise ValueError("Select a recording with elapsed_s and channel columns.")
            times = []
            values = {key: [] for key in columns}
            for row in reader:
                elapsed = number(row["elapsed_s"])
                if not math.isfinite(elapsed) or (times and elapsed < times[-1]):
                    raise ValueError(f"Invalid elapsed time on line {reader.line_num}.")
                times.append(elapsed)
                for key, column in columns.items():
                    values[key].append(number(row[column]))
        if not times:
            raise ValueError("The recording contains no samples.")

        drops = None
        try:
            with path.with_name(path.stem + "_events.csv").open(
                encoding="utf-8-sig", newline=""
            ) as stream:
                reader = csv.DictReader(stream)
                if not {"elapsed_s", "channel", "event"} <= set(reader.fieldnames or []):
                    raise ValueError("Invalid companion event file header.")
                drops = dict.fromkeys(CHANNELS, 0)
                for row in reader:
                    if row["event"] == "DROP":
                        channel = int(row["channel"])
                        if channel not in drops:
                            raise ValueError(f"Invalid event channel on line {reader.line_num}.")
                        drops[channel] += 1
        except FileNotFoundError:
            pass

        summaries = {}
        for key, samples in values.items():
            valid = [sample for sample in samples if math.isfinite(sample)]
            summaries[key] = (
                (min(valid), max(valid), statistics.fmean(valid)) if valid else (None,) * 3,
                len(valid), len(samples) - len(valid),
            )
        return cls(path, times, values, drops, summaries)


def format_value(value):
    return "N/A" if value is None else f"{value:.5g}"


def draw_chart(width, height, bounds, metric, series, text, line, dot):
    left, top, right, bottom = 73, 24, width - 25, height - 52
    if right <= left or bottom <= top:
        return
    start, end = bounds
    visible = []
    peak = 0.001
    for recording, channel, style in series:
        times = recording.times
        samples = recording.values[channel, metric]
        first = bisect.bisect_left(times, start)
        last = bisect.bisect_right(times, end)
        points = list(zip(times[first:last], samples[first:last]))
        # Clip line segments at the viewport boundaries without joining gaps.
        for index, boundary, insert in ((first, start, True), (last, end, False)):
            if (0 < index < len(times) and times[index - 1] < boundary < times[index]
                    and math.isfinite(samples[index - 1]) and math.isfinite(samples[index])):
                fraction = (boundary - times[index - 1]) / (times[index] - times[index - 1])
                point = (boundary, samples[index - 1] + fraction * (samples[index] - samples[index - 1]))
                if insert:
                    points.insert(0, point)
                else:
                    points.append(point)
        peak = max(peak, max((value for _, value in points if math.isfinite(value)), default=0))
        palette = COLORS if style == 3 else COMPARISON_COLORS
        visible.append((points, palette[channel - 1], style))
    peak *= 1.08

    for tick in range(6):
        fraction = tick / 5
        x = left + fraction * (right - left)
        y = bottom - fraction * (bottom - top)
        line([(left, y), (right, y)], "#dee4e9", 1)
        line([(x, top), (x, bottom)], "#dee4e9", 1)
        text(left - 8, y, f"{fraction * peak:.3g}", "e", "#283440")
        text(x, bottom + 15, f"{start + fraction * (end - start):.5g}", "center", "#283440")
    text(left, 11, f"{metric} (V)", "w", "#283440")
    text((left + right) / 2, height - 12, "Elapsed time (s)", "center", "#283440")

    def draw_run(run, color, stroke):
        if len(run) > 1:
            line(run, color, stroke)
        elif run:
            dot(*run[0], color)

    for points, color, style in visible:
        run = []
        for elapsed, value in points:
            if math.isfinite(value):
                run.append((left + (elapsed - start) / (end - start) * (right - left),
                            bottom - value / peak * (bottom - top)))
            else:
                draw_run(run, color, style)
                run = []
        draw_run(run, color, style)


class AnalysisView:
    def __init__(self, parent):
        self.window = tk.Toplevel(parent)
        self.window.title("Siglent LAN Logger 1.1 - Recording analysis")
        self.window.geometry("1040x740")
        self.window.minsize(720, 600)
        self.recordings = []
        self.bounds = None
        self.drag = None

        tools = ttk.Frame(self.window, padding=8)
        tools.pack(fill="x")
        for label, command in (
            ("Open CSV", self.open_primary), ("Compare CSV", self.open_comparison),
            ("Clear comparison", self.clear_comparison), ("Reset zoom", self.reset),
            ("Export PNG", lambda: self.save("PNG")), ("Export PDF", lambda: self.save("PDF")),
        ):
            ttk.Button(tools, text=label, command=command).pack(side="left", padx=2)
        filters = ttk.Frame(self.window, padding=(10, 0))
        filters.pack(fill="x")
        self.metric = tk.StringVar(value="Vpp")
        selector = ttk.Combobox(filters, textvariable=self.metric, values=METRICS,
                                state="readonly", width=6)
        selector.pack(side="left", padx=(0, 12))
        selector.bind("<<ComboboxSelected>>", self.refresh)
        self.channels = {channel: tk.BooleanVar(value=True) for channel in CHANNELS}
        for channel, variable in self.channels.items():
            ttk.Checkbutton(filters, text=f"CH{channel}", variable=variable,
                            command=self.refresh).pack(side="left")
        ttk.Label(filters, text="Scroll to zoom in time · Drag to pan").pack(side="right")

        self.legend = ttk.Label(self.window, padding=(12, 6), wraplength=690)
        self.legend.pack(fill="x")
        self.canvas = tk.Canvas(self.window, background="white", highlightthickness=0)
        self.canvas.pack(fill="both", expand=True, padx=10)
        self.canvas.bind("<Configure>", self.draw)
        self.canvas.bind("<MouseWheel>", self.zoom)
        self.canvas.bind("<Button-4>", self.zoom)
        self.canvas.bind("<Button-5>", self.zoom)
        self.canvas.bind("<ButtonPress-1>", self.begin_pan)
        self.canvas.bind("<B1-Motion>", self.pan)
        self.canvas.bind("<ButtonRelease-1>", self.end_pan)

        ttk.Label(self.window, text="Whole-recording statistics · Drops are Vpp events",
                  padding=(12, 6)).pack(anchor="w")
        columns = ("Recording", "Channel", "Min (V)", "Max (V)", "Mean (V)",
                   "Valid", "Missing", "Drops")
        self.table = ttk.Treeview(self.window, columns=columns, show="headings", height=8)
        for column in columns:
            self.table.heading(column, text=column)
            self.table.column(column, width=82, minwidth=55, anchor="center")
        self.table.pack(fill="x", padx=10, pady=(0, 10))
        self.refresh()

    def choose(self):
        return filedialog.askopenfilename(parent=self.window, filetypes=[("CSV", "*.csv")])

    def open_primary(self):
        path = self.choose()
        if path:
            self.load_primary(path)

    def load_primary(self, path):
        recording = self.read(path)
        if recording:
            self.recordings = [recording]
            for variable in self.channels.values():
                variable.set(True)
            self.reset()

    def open_comparison(self):
        if not self.recordings:
            messagebox.showinfo("Compare CSV", "Open the first recording with Open CSV.",
                                parent=self.window)
            return
        path = self.choose()
        if path:
            recording = self.read(path)
            if recording:
                self.recordings = [self.recordings[0], recording]
                self.reset()

    def read(self, path):
        try:
            return Recording.load(path)
        except (OSError, ValueError, csv.Error) as error:
            messagebox.showerror("Open recording", str(error), parent=self.window)
            return None

    def clear_comparison(self):
        self.recordings = self.recordings[:1]
        self.reset()

    def series(self):
        metric = self.metric.get()
        return [
            (recording, channel, 3 if index == 0 else 1)
            for index, recording in enumerate(self.recordings)
            for channel, enabled in self.channels.items()
            if enabled.get() and (channel, metric) in recording.values
        ]

    def rows(self):
        metric = self.metric.get()
        for index, recording in enumerate(self.recordings):
            for channel, enabled in self.channels.items():
                key = (channel, metric)
                if not enabled.get() or key not in recording.summaries:
                    continue
                summary, valid, missing = recording.summaries[key]
                yield (chr(65 + index), f"CH{channel}", *map(format_value, summary), valid,
                       missing, "N/A" if recording.drops is None else recording.drops[channel])

    def legend_lines(self):
        return [f"{chr(65 + index)} · {'thick' if index == 0 else 'thin'} · {recording.path.name}"
                for index, recording in enumerate(self.recordings)]

    def refresh(self, event=None):
        self.legend.config(text="\n".join(self.legend_lines()) or "Open a recorded CSV file.")
        self.table.delete(*self.table.get_children())
        for row in self.rows():
            self.table.insert("", "end", values=row)
        self.draw()

    def full_end(self):
        return max(0.001, max((r.times[-1] for r in self.recordings), default=1))

    def reset(self):
        self.bounds = (0, self.full_end())
        self.refresh()

    def set_view(self, start, span):
        limit = self.full_end()
        span = min(span, limit)
        start = min(max(0, start), limit - span)
        self.bounds = start, start + span
        self.draw()

    def zoom(self, event):
        width = self.canvas.winfo_width() - 98
        if not self.recordings or width <= 0:
            return
        fraction = min(1, max(0, (event.x - 73) / width))
        start, end = self.bounds
        span = end - start
        button = getattr(event, "num", None)
        zoom_in = button == 4 if button in (4, 5) else event.delta > 0
        new_span = min(self.full_end(), max(0.001, span * (0.8 if zoom_in else 1.25)))
        self.set_view(start + fraction * (span - new_span), new_span)

    def begin_pan(self, event):
        if self.recordings:
            self.drag = event.x, self.bounds

    def pan(self, event):
        width = self.canvas.winfo_width() - 98
        if self.drag and width > 0:
            origin, (start, end) = self.drag
            self.set_view(start + (origin - event.x) * (end - start) / width, end - start)

    def end_pan(self, event):
        self.drag = None

    def draw(self, event=None):
        canvas = self.canvas
        canvas.delete("all")
        if not self.recordings:
            return
        series = self.series()
        draw_chart(
            canvas.winfo_width(), canvas.winfo_height(), self.bounds, self.metric.get(), series,
            lambda x, y, label, anchor, color: canvas.create_text(
                x, y, text=label, anchor=anchor, fill=color),
            lambda points, color, width: canvas.create_line(
                *points, fill=color, width=width),
            lambda x, y, color: canvas.create_oval(x-2, y-2, x+2, y+2, fill=color, outline=""),
        )
        for index, channel in enumerate(sorted({channel for _, channel, _ in series})):
            canvas.create_text(180 + 54 * index, 11, text=f"CH{channel}",
                               fill=COLORS[channel - 1])

    def save(self, kind):
        if not self.series():
            messagebox.showinfo("Export", "Open a recording and select a recorded channel.",
                                parent=self.window)
            return
        suffix = "." + kind.lower()
        path = filedialog.asksaveasfilename(
            parent=self.window, defaultextension=suffix,
            initialfile=self.recordings[0].path.stem + suffix,
            filetypes=[(kind, "*" + suffix)],
        )
        if path:
            try:
                self.export(path, kind)
            except ImportError:
                messagebox.showerror("Export", "Install Pillow as described in README.md.",
                                     parent=self.window)
            except (OSError, ValueError) as error:
                messagebox.showerror("Export", str(error), parent=self.window)

    def export(self, path, kind):
        from PIL import Image, ImageDraw, ImageFont

        scale = 2
        width, plot_height = 1120, 485
        legend = self.legend_lines()
        rows = list(self.rows())
        plot_top = 54 + 23 * len(legend)
        height = plot_top + plot_height + 84 + 24 * len(rows)
        image = Image.new("RGB", (scale * width, scale * height), "white")
        painter = ImageDraw.Draw(image)
        font = ImageFont.load_default(size=scale * 15)
        ink = "#283440"

        def text(x, y, label, anchor="w", color=ink):
            painter.text((x * scale, y * scale), label, font=font, fill=color,
                         anchor={"w": "lm", "e": "rm", "center": "mm"}[anchor])

        text(22, 23, "Siglent LAN Logger 1.1 · Recording analysis")
        for index, label in enumerate(legend):
            while font.getlength(label) > (width - 44) * scale:
                label = label[:-2].rstrip("…") + "…"
            text(22, 53 + index * 23, label)
        series = self.series()
        for index, channel in enumerate(sorted({channel for _, channel, _ in series})):
            text(180 + 54 * index, plot_top + 11, f"CH{channel}", "center", COLORS[channel - 1])

        def dot(x, y, color):
            y += plot_top
            painter.ellipse(((x-2)*scale, (y-2)*scale, (x+2)*scale, (y+2)*scale), fill=color)

        draw_chart(
            width, plot_height, self.bounds, self.metric.get(), series,
            lambda x, y, label, anchor, color: text(x, y + plot_top, label, anchor, color),
            lambda points, color, stroke: painter.line(
                [(x * scale, (y + plot_top) * scale) for x, y in points],
                fill=color, width=stroke * scale),
            dot,
        )
        y = plot_top + plot_height + 21
        text(22, y, "Whole-recording statistics · Drops are Vpp events · N/A = unavailable")
        headers = ("Recording", "Channel", "Min (V)", "Max (V)", "Mean (V)",
                   "Valid", "Missing", "Drops")
        for index, row in enumerate([headers, *rows]):
            for column, value in enumerate(row):
                text(22 + column * 138, y + 24 * (index + 1), str(value))
        if kind == "PDF":
            image.save(path, format=kind, resolution=220)
        else:
            image.save(path, format=kind, dpi=(220, 220))
