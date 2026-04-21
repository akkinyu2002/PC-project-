# System Optimizer

Single-file Python service that monitors system stress and applies policy actions to top processes.

## Install

```powershell
py -3 -m pip install -r requirements.txt
```

## Run

```powershell
py -3 optimizer.py --config config.yaml --mode suggest
```

One-cycle validation:

```powershell
py -3 optimizer.py --once --mode suggest
```

## Build executable

```powershell
py -3 -m pip install pyinstaller
pyinstaller --onefile optimizer.py
```

## Create installable Windows app

Use the build script:

```powershell
.\build_windows.ps1 -Version 1.0.0
```

Outputs:
- `dist\SystemOptimizer.exe`
- `release\SystemOptimizerSetup_1.0.0.exe` (if Inno Setup is installed)

If Inno Setup is not installed yet:
1. Install Inno Setup (which provides `iscc`)
2. Re-run `.\build_windows.ps1 -Version 1.0.0`

## Config

Edit `config.yaml`:
- Thresholds (`cpu`, `ram`, optional `gpu`, `sustain_seconds`)
- Sampling (`interval_seconds`, `top_k`)
- Policy (`mode`, `cooldown_seconds`, `max_kills_per_cycle`)
- `whitelist` / `blacklist`
- Weighted ranking (`weights.cpu`, `weights.ram`)
- Logging destination/level

The daemon supports config hot-reload by file modification time.

## Safety defaults

- Default mode: `suggest` (logs actions but does not execute)
- Whitelist protection
- Per-process cooldown
- Escalation (`nice -> suspend -> terminate`)
- Optional blacklist (immediate terminate preference)
