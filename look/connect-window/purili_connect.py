#!/usr/bin/python3
"""The Connect screen, for the launcher that starts Tor before the browser.

Runs outside the network wall and never uses the network. The launcher writes
one JSON object per line to standard input:

  {"state": "connecting", "percent": 14, "text": "Handshaking with a relay"}
  {"state": "connected"}
  {"state": "failed", "title": "Could not connect to Tor.", "detail": "..."}

The window closes after "connected". Closing it earlier means Cancel.
"""
import ctypes
import json
import math
import sys
from pathlib import Path

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango, PangoCairo  # noqa: E402

FONT_FILE = Path(__file__).resolve().parent / "HankenGrotesk.ttf"
FONT = "Hanken Grotesk"
FRAME, RAISED, SAGE, SOFT, PAPER, INK = (
    "#26331f", "#405234", "#9baa86", "#aebc9b", "#f3f2ee", "#15150f")
CSS = f"""
window.purili {{ background: {FRAME}; color: #fff; font-family: "{FONT}", sans-serif; }}
.purili headerbar {{ background: {FRAME}; color: #fff; border: none; box-shadow: none; }}
.purili windowcontrols button {{ color: #fff; }}
.purili .title-text {{ font-size: 36px; font-weight: 650; letter-spacing: -1px; }}
.purili .body {{ font-size: 18px; color: #cdd6c0; }}
.purili .step {{ font-size: 15px; color: {SOFT}; }}
.purili progressbar trough {{ min-height: 5px; background: {RAISED}; border: none; border-radius: 9px; }}
.purili progressbar progress {{ min-height: 5px; background: {SAGE}; border: none; border-radius: 9px; }}
.purili button.pill {{ background: {RAISED}; color: #fff; border: none; box-shadow: none; border-radius: 99px;
  padding: 11px 28px; font-size: 16px; font-weight: 600; }}
.purili button.pill:hover {{ background: #4d613f; }}
.purili button.pill:focus-visible {{ outline: 2px solid {PAPER}; outline-offset: 3px; }}
"""
# Name, what it knows, centre, label position. The same drawing as connect.html.
ROUTE = [
    ("you", "You", "Only the first relay sees your address", (80, 640), (144, 636)),
    ("relay", "First relay", "Knows you, not the website", (220, 470), (284, 466)),
    ("relay", "Second relay", "Knows neither", (120, 290), (184, 296)),
    ("relay", "Third relay", "Knows the site, not you", (360, 210), (424, 216)),
    ("site", "Website", "Sees the third relay", (470, 90), (402, 82)),
]
LIT_AT = (10, 50, 95)  # percent at which each relay lights up


def colour(cr, value):
    rgba = Gdk.RGBA()
    rgba.parse(value)
    cr.set_source_rgba(rgba.red, rgba.green, rgba.blue, 1)


def label(text, *classes, wrap=44):
    return Gtk.Label(label=text, xalign=0, wrap=True, max_width_chars=wrap, css_classes=list(classes))


class Connect:
    def __init__(self):
        self.loop = GLib.MainLoop()
        self.state = "connecting"
        self.percent = 0
        window = self.window = Gtk.Window(title="Purili Browser", default_width=1080, default_height=680, css_classes=["purili"])
        window.set_titlebar(Gtk.HeaderBar(title_widget=Gtk.Label(label="Purili Browser")))
        window.connect("close-request", lambda _w: self.loop.quit())

        self.title = label("Connecting to Tor", "title-text", wrap=18)
        self.body = label("Every site opens through the Tor network, so it doesn’t see your real IP address, unless you choose otherwise.", "body")
        self.bar = Gtk.ProgressBar(margin_top=10)
        self.step = label("", "step", wrap=52)
        self.button = Gtk.Button(label="Cancel", halign=Gtk.Align.START, margin_top=14, css_classes=["pill"])
        self.button.connect("clicked", lambda _b: window.close())
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16, valign=Gtk.Align.CENTER, margin_start=64, margin_end=24, width_request=420, hexpand=False)
        for child in (self.title, self.body, self.bar, self.step, self.button):
            text.append(child)
        self.drawing = Gtk.DrawingArea(hexpand=True, vexpand=True, content_width=440, content_height=520, margin_end=24, margin_bottom=24, accessible_role=Gtk.AccessibleRole.PRESENTATION)
        self.drawing.set_draw_func(self.draw)
        box = Gtk.Box(spacing=24)
        box.append(text)
        box.append(self.drawing)
        window.set_child(box)
        window.present()

    def draw(self, _area, cr, width, height):
        scale = min(width / 610, height / 720)
        if scale <= 0:
            return
        cr.translate((width - 610 * scale) / 2, (height - 720 * scale) / 2)
        cr.scale(scale, scale)
        cr.set_line_cap(1)  # round
        colour(cr, SAGE)
        cr.set_line_width(5)
        cr.set_dash([1, 13])
        for *_, centre, _label in ROUTE:
            cr.line_to(*centre)
        cr.stroke()
        cr.set_dash([])
        relay = 0
        for kind, name, detail, (x, y), at in ROUTE:
            lit = kind == "relay" and self.percent >= LIT_AT[relay]
            relay += kind == "relay"
            colour(cr, PAPER if kind != "relay" else SAGE if lit else RAISED)
            cr.new_path()
            cr.arc(x, y, 46, 0, 2 * math.pi)
            cr.fill()
            colour(cr, "#ffffff" if kind == "relay" and not lit else INK)
            cr.set_line_width(2.6)
            if kind == "relay":
                for dy in (-8, 8):
                    cr.move_to(x - 18, y + dy)
                    cr.line_to(x + 18, y + dy)
            elif kind == "you":
                cr.rectangle(x - 20, y - 16, 40, 27)
                cr.move_to(x - 26, y + 18)
                cr.line_to(x + 26, y + 18)
            else:
                cr.arc(x, y, 21, 0, 2 * math.pi)
                cr.move_to(x - 21, y)
                cr.line_to(x + 21, y)
                cr.new_sub_path()
                cr.save()
                cr.translate(x, y)
                cr.scale(9, 21)
                cr.arc(0, 0, 1, 0, 2 * math.pi)
                cr.restore()
            cr.stroke()
            for text, dy, weight, size, tone in ((name, 0, Pango.Weight.SEMIBOLD, 16, "#ffffff"), (detail, 22, Pango.Weight.NORMAL, 15, SOFT)):
                layout = PangoCairo.create_layout(cr)
                font = Pango.FontDescription(FONT)
                font.set_weight(weight)
                font.set_absolute_size(size * Pango.SCALE)
                layout.set_font_description(font)
                layout.set_text(text)
                left = at[0] - (layout.get_pixel_size()[0] if kind == "site" else 0)
                cr.move_to(left, at[1] + dy - layout.get_baseline() / Pango.SCALE)
                colour(cr, tone)
                PangoCairo.show_layout(cr, layout)

    def read(self, channel, _condition):
        status, line, _length, _end = channel.read_line()
        if status == GLib.IOStatus.EOF:
            if self.state == "connecting":  # the launcher is gone
                self.loop.quit()
            return False
        try:
            message = json.loads(line)
            state = message["state"]
        except (TypeError, ValueError, KeyError):
            return True  # not a message this version knows
        if state == "connected":
            self.loop.quit()
            return False
        if state == "connecting" and self.state == "connecting":
            self.percent = max(0, min(100, int(message.get("percent") or 0)))
            self.bar.set_fraction(self.percent / 100)
            self.step.set_text(str(message.get("text") or ""))
            self.drawing.queue_draw()
        elif state == "failed":
            self.state = state
            self.percent = 0
            self.title.set_text(str(message.get("title") or "Could not connect to Tor.").rstrip("."))
            self.body.set_text(str(message.get("detail") or ""))
            self.bar.set_visible(False)
            self.step.set_text("Nothing was opened, so no website saw your address.")
            self.button.set_label("Close")
            self.drawing.queue_draw()
        return True

    def run(self):
        channel = GLib.IOChannel.unix_new(sys.stdin.fileno())
        channel.set_encoding("UTF-8")
        GLib.io_add_watch(channel, GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN | GLib.IOCondition.HUP, self.read)
        self.loop.run()


def main():
    # Our font, for this program only. Without it the system's font is used.
    try:
        ctypes.CDLL("libfontconfig.so.1").FcConfigAppFontAddFile(None, str(FONT_FILE).encode())
    except (OSError, AttributeError):
        pass
    if not Gtk.init_check():
        sys.exit("purili_connect: no display")
    provider = Gtk.CssProvider()
    Gtk.Settings.get_default().set_property("gtk-application-prefer-dark-theme", True)
    provider.load_from_data(CSS.encode())
    Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    Connect().run()


if __name__ == "__main__":
    main()
