import asyncio
import argparse
import sys

from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, Container
from textual.widgets import Header, Footer, Static, DataTable, Input, Button, Label
from textual.binding import Binding
from textual.reactive import reactive
from textual import work

from pydoover.docker.platform import PlatformInterface


class ConnectionStatus(Static):
    status = reactive("Disconnected")
    poll_hz = reactive(1.0)

    def render(self):
        if self.status == "Connected":
            return f"[green bold]● Connected[/]  |  Poll: {self.poll_hz:.1f} Hz"
        elif self.status == "Connecting":
            return f"[yellow bold]● Connecting...[/]"
        else:
            return f"[red bold]● {self.status}[/]"


class IOPanel(Static):
    """Panel for a single IO type (DI, DO, AI, AO)."""

    def __init__(self, io_type: str, channels: list[int], writable: bool = False, **kwargs):
        super().__init__(**kwargs)
        self.io_type = io_type
        self.channels = channels
        self.writable = writable
        self.values: dict[int, str] = {ch: "---" for ch in channels}

    def compose(self) -> ComposeResult:
        yield Label(f" {self.io_type} ", classes="io-panel-title")
        table = DataTable(id=f"table-{self.io_type}", classes="io-table")
        table.cursor_type = "row"
        yield table
        if self.writable:
            with Horizontal(classes="write-controls"):
                yield Input(
                    placeholder=f"ch {'val' if self.io_type == 'AO' else '0/1'}  (e.g. 0 {'5.0' if self.io_type == 'AO' else '1'})",
                    id=f"input-{self.io_type}",
                    classes="write-input",
                )
                yield Button(f"Set {self.io_type}", id=f"btn-{self.io_type}", variant="primary", classes="write-btn")

    def on_mount(self):
        table = self.query_one(f"#table-{self.io_type}", DataTable)
        table.add_column("Channel", key="channel", width=10)
        table.add_column("Value", key="value", width=16)
        for ch in self.channels:
            table.add_row(f"{self.io_type}{ch}", self.values[ch], key=str(ch))

    def update_values(self, new_values: dict[int, str]):
        table = self.query_one(f"#table-{self.io_type}", DataTable)
        for ch, val in new_values.items():
            if ch in self.values:
                self.values[ch] = val
                table.update_cell(str(ch), "value", val)


class PltIfaceClientApp(App):
    CSS = """
    Screen {
        layout: vertical;
    }

    #status-bar {
        height: 1;
        dock: top;
        background: $surface;
        padding: 0 1;
    }

    #io-container {
        layout: grid;
        grid-size: 2 2;
        grid-gutter: 1;
        padding: 1;
    }

    IOPanel {
        border: round $primary;
        height: 1fr;
        padding: 0 1;
    }

    .io-panel-title {
        text-style: bold;
        color: $text;
        background: $primary;
        text-align: center;
        width: 100%;
        height: 1;
    }

    .io-table {
        height: 1fr;
    }

    .write-controls {
        height: 3;
        dock: bottom;
        align: left middle;
    }

    .write-input {
        width: 1fr;
    }

    .write-btn {
        width: auto;
        min-width: 12;
    }

    #error-bar {
        height: auto;
        max-height: 3;
        dock: bottom;
        background: $error;
        color: $text;
        padding: 0 1;
        display: none;
    }
    """

    TITLE = "Platform Interface Client"
    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("r", "refresh", "Refresh Now"),
        Binding("plus", "speed_up", "Speed Up"),
        Binding("minus", "slow_down", "Slow Down"),
    ]

    def __init__(self, uri: str = "localhost:50053", poll_hz: float = 1.0):
        super().__init__()
        self.uri = uri
        self.poll_hz = poll_hz
        self.plt_iface = PlatformInterface(app_key="plt-iface-client", plt_uri=uri)
        self.io_table: dict | None = None
        self.panels: dict[str, IOPanel] = {}
        self._polling = False

    def compose(self) -> ComposeResult:
        yield Header()
        yield ConnectionStatus(id="status-bar")
        yield Container(id="io-container")
        yield Static(id="error-bar")
        yield Footer()

    def on_mount(self):
        self.sub_title = self.uri
        self.connect_and_start()

    @work(exclusive=True)
    async def connect_and_start(self):
        status = self.query_one("#status-bar", ConnectionStatus)
        status.status = "Connecting"

        try:
            self.io_table = await self.plt_iface.fetch_io_table()
        except Exception as e:
            status.status = f"Error: {e}"
            self.show_error(f"Failed to fetch IO table: {e}")
            return

        if not self.io_table:
            status.status = "Error: Empty IO table"
            return

        status.status = "Connected"
        status.poll_hz = self.poll_hz

        container = self.query_one("#io-container", Container)

        io_types = [
            ("DI", False),
            ("DO", True),
            ("AI", False),
            ("AO", True),
        ]

        for io_type, writable in io_types:
            channels = self.io_table.get(io_type, [])
            if channels:
                panel = IOPanel(io_type, channels, writable=writable)
                self.panels[io_type] = panel
                await container.mount(panel)

        self._polling = True
        self.poll_loop()

    @work(exclusive=True, group="poll")
    async def poll_loop(self):
        while self._polling:
            try:
                await self.poll_once()
            except Exception as e:
                self.show_error(f"Poll error: {e}")
            await asyncio.sleep(1.0 / self.poll_hz)

    async def poll_once(self):
        tasks = {}

        if "DI" in self.panels:
            channels = self.io_table["DI"]
            tasks["DI"] = self.plt_iface.fetch_di(*channels)

        if "DO" in self.panels:
            channels = self.io_table["DO"]
            tasks["DO"] = self.plt_iface.fetch_do(*channels)

        if "AI" in self.panels:
            channels = self.io_table["AI"]
            tasks["AI"] = self.plt_iface.fetch_ai(*channels)

        if "AO" in self.panels:
            channels = self.io_table["AO"]
            tasks["AO"] = self.plt_iface.fetch_ao(*channels)

        results = await asyncio.gather(*tasks.values(), return_exceptions=True)

        errors = []
        for io_type, result in zip(tasks.keys(), results):
            if isinstance(result, Exception):
                errors.append(f"{io_type}: {result}")
                continue

            channels = self.io_table[io_type]
            if not isinstance(result, list):
                result = [result]

            if io_type in ("DI", "DO"):
                values = {
                    ch: format_bool(v)
                    for ch, v in zip(channels, result)
                }
            else:
                values = {
                    ch: format_float(v)
                    for ch, v in zip(channels, result)
                }

            self.panels[io_type].update_values(values)

        if errors:
            self.show_error(" | ".join(errors))
        else:
            self.hide_error()

    def on_button_pressed(self, event: Button.Pressed):
        button_id = event.button.id
        if button_id == "btn-DO":
            self.write_do()
        elif button_id == "btn-AO":
            self.write_ao()

    @work(exclusive=True, group="write")
    async def write_do(self):
        inp = self.query_one("#input-DO", Input)
        try:
            parts = inp.value.strip().split()
            if len(parts) != 2:
                self.show_error("DO format: <channel> <0 or 1>")
                return
            ch = int(parts[0])
            val = bool(int(parts[1]))
            await self.plt_iface.set_do(ch, val)
            inp.value = ""
            self.hide_error()
        except Exception as e:
            self.show_error(f"DO write error: {e}")

    @work(exclusive=True, group="write")
    async def write_ao(self):
        inp = self.query_one("#input-AO", Input)
        try:
            parts = inp.value.strip().split()
            if len(parts) != 2:
                self.show_error("AO format: <channel> <value>")
                return
            ch = int(parts[0])
            val = float(parts[1])
            await self.plt_iface.set_ao(ch, val)
            inp.value = ""
            self.hide_error()
        except Exception as e:
            self.show_error(f"AO write error: {e}")

    def action_refresh(self):
        if self._polling:
            self.poll_once_background()

    @work(group="manual-poll")
    async def poll_once_background(self):
        await self.poll_once()

    def action_speed_up(self):
        self.poll_hz = min(self.poll_hz * 2, 20.0)
        status = self.query_one("#status-bar", ConnectionStatus)
        status.poll_hz = self.poll_hz

    def action_slow_down(self):
        self.poll_hz = max(self.poll_hz / 2, 0.1)
        status = self.query_one("#status-bar", ConnectionStatus)
        status.poll_hz = self.poll_hz

    def show_error(self, msg: str):
        error_bar = self.query_one("#error-bar", Static)
        error_bar.update(f"[bold]{msg}[/]")
        error_bar.styles.display = "block"

    def hide_error(self):
        error_bar = self.query_one("#error-bar", Static)
        error_bar.styles.display = "none"


def format_bool(val) -> str:
    if val is None:
        return "---"
    if val:
        return "[green bold]HIGH (1)[/]"
    return "[dim]LOW  (0)[/]"


def format_float(val) -> str:
    if val is None:
        return "---"
    return f"{val:.4f}"


def main():
    parser = argparse.ArgumentParser(description="Platform Interface TUI Viewer")
    parser.add_argument(
        "uri",
        nargs="?",
        default="localhost:50053",
        help="gRPC URI of platform_iface service (default: localhost:50053)",
    )
    parser.add_argument(
        "--hz",
        type=float,
        default=1.0,
        help="Polling rate in Hz (default: 1.0)",
    )
    args = parser.parse_args()

    app = PltIfaceClientApp(uri=args.uri, poll_hz=args.hz)
    app.run()


if __name__ == "__main__":
    main()
