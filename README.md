# plt-iface-client

Terminal UI viewer for the Doover Platform Interface. Monitors and controls Digital/Analog I/O channels over gRPC in real time.

## Usage

```bash
uv run plt-iface-viewer <uri>
```

For example:

```bash
uv run plt-iface-viewer localhost:50053
```

### Options

| Argument | Description | Default |
|----------|-------------|---------|
| `uri` | gRPC URI of the platform_iface service | `localhost:50053` |
| `--hz` | Polling rate in Hz | `1.0` |

```bash
# Poll at 5 Hz
uv run plt-iface-viewer localhost:50053 --hz 5
```

## Keybindings

| Key | Action |
|-----|--------|
| `q` | Quit |
| `r` | Refresh now |
| `+` | Speed up polling (max 20 Hz) |
| `-` | Slow down polling (min 0.1 Hz) |

## Features

- Live grid view of DI, DO, AI, and AO channels
- Write to DO (digital) and AO (analog) outputs directly from the TUI
- Adjustable poll rate
- Color-coded connection status and digital values

## Requirements

- Python >= 3.11
- A running `platform_iface` gRPC service
