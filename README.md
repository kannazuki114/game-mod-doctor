# Game Mod Doctor

**English** | [简体中文](README.zh-CN.md) | [日本語](README.ja.md) | [한국어](README.ko.md)

An Agent Skill for **Google Antigravity** (compatible with the [Agent Skills](https://agentskills.io/) open standard) to diagnose modded game crashes, resolve Steam Workshop load-order conflicts, apply hash-verified reversible fixes, and perform offline static malware/trojan audits — built with **Python 3.13+ standard library only** (zero third-party dependencies).

## Key Features

- **Read-Only Evidence & Dependency Diagnosis (`discover`, `scan`)**
  - Auto-discovers games across multiple Steam libraries (with cross-library Workshop fallback) and Windows redirected `Documents` folders.
  - Separates downloaded packages, installed files, configured active lists, and runtime log evidence to detect missing prerequisites, disabled dependencies, version mismatches, duplicate IDs, load-order cycles, and first fatal log errors.
- **Transactional, Reversible Repairs (`plan`, `apply`, `history`, `restore`, `bisect`, `record`)**
  - Every mutation requires a preview digest (`plan` -> `apply --confirm <digest>`), checks running game/manager processes, verifies file fingerprints before and after writing, and writes an undo journal to `%LOCALAPPDATA%\GameModDoctor` for safe rollback.
  - Supports dependency-complete binary-search isolation (`bisect`) and cross-run history comparison (`record` / `history`).
- **Offline Static Malware & Trojan Audit (`audit`, `scan --audit`)**
  - Strictly read-only — never executes, imports, or auto-deletes inspected files, skips symlinks/junctions, and enforces zip-bomb/size limits.
  - Inspects disguised double extensions, hidden `MZ`/`PE` headers inside media/data files, PE/.NET assemblies (both ASCII/UTF-8 and UTF-16LE `#US` string heaps), nested `.zip` / `.jar` (`.class` constants) / `.tmod` (`.dll`) archives, Lua/Shell scripts, and Noita sandbox-escape flags.
  - Produces severity-tiered findings (`critical` / `high` / `medium` / `info`) with sanitized evidence, SHA-256 hashes, and VirusTotal hash-lookup URLs (no local files are ever uploaded).
- **Non-Destructive Compatibility Patches (`--patch`, `export-patch`)**
  - Generates standalone local patches without modifying vanilla files or original mods (Barotrauma item XML scalar merges and Stardew Valley Content Patcher 2.x packs).

## Supported Games

### Dedicated Adapters (15 Games)

| Game | AppID | Mode | Highlights |
| --- | --- | --- | --- |
| **Barotrauma** | `602960` | Read + Reversible Write | `config_player.xml` regular package ordering, toggling, item XML patches |
| **Kenshi** | `233860` | Read + Reversible Write | `data/mods.cfg` ordering & toggling |
| **Slay the Spire 2** | `2868840` | Read + Reversible Write | Per-Steam-account `settings.save`, master toggle, dependency & Godot log checks |
| **Stardew Valley** | `413150` | Read + Reversible Toggle | SMAPI `manifest.json`, dot-prefix toggling (auto-protects Vortex-managed installs), Content Patcher export |
| **tModLoader** | `1281930` | Read + Reversible Toggle | Pure-stdlib `.tmod` binary `Info` dependency parser, multi-version Workshop selection, `enabled.json` |
| **Slay the Spire** | `646570` | Read + Reversible Write | ModTheSpire `mod_lists.json` profiles, `.jar` `ModTheSpire.json` dependency resolution |
| **Project Zomboid** | `108600` | Read + Reversible Write | Build 41 & Build 42 `mod.info` variants, lossless `mods { ... }` block edits in `default.txt` / save `mods.txt` |
| **The Binding of Isaac: Rebirth** | `250900` | Read + Reversible Toggle | `metadata.xml`, Repentance/Repentance+ `options.ini` `EnableMods` check, transactional `disable.it` toggling |
| **Noita** | `881100` | Read + Reversible Write | `mod.xml` / `mod_id.txt` / `compatibility.xml`, per-slot `mod_config.xml` ordering & toggling |
| **Darkest Dungeon** | `262060` | Read-Only Analysis | `project.xml`, asset overlap inspection, binary save protection |
| **Elin** | `2135150` | Read-Only Analysis | `package.xml` `loadPriority`, `loadorder.txt`, BepInEx & Unity logs |
| **Don't Starve Together** | `322330` | Read-Only Analysis | Static Lua lexical parsing of `modinfo.lua`, `Master`/`Caves` `modoverrides.lua` shard mismatch checks |
| **Stellaris** | `281990` | Read-Only Analysis | `dlc_load.json` & `.mod` ghost-path detection, bottom-wins load order, `replace_path` conflicts |
| **VPet Simulator** | `1920960` | Read-Only Analysis | `info.lps` & `Setting.lps` (`onmod` / `passmod`), unapproved DLL code-mod alerts |
| **Probably Stolen** | `4348910` | Read-Only Analysis | Native Unity `manifest.xml`, `<Prerequisites>`, `<Assemblies>` DLL/collision checks, `<Capabilities>`, `Player.log` `[ModLoader]`/`[ModSteamGuard]` |

### Enhanced Generic Mode (`generic`)
- Works read-only for any other Steam or custom-installed game, automatically recognizing `BepInEx` (including Workshop-hosted BepInEx via `doorstop_config.ini`), `MelonLoader`, `info.ini`, `manifest.json`, `mod.xml`, `workshop.json`, and common log formats.

## Installation (Google Antigravity)

### Global Skill (Recommended)
Clone or copy this repository into your Antigravity personal global skills directory:

```powershell
git clone https://github.com/kannazuki114/game-mod-doctor.git "$env:USERPROFILE\.gemini\config\skills\game-mod-doctor"
```

Antigravity automatically discovers `~/.gemini/config/skills/game-mod-doctor/SKILL.md` on the next turn (compatible with Antigravity App, Antigravity CLI, and Antigravity IDE). You can invoke it naturally or explicitly via `/game-mod-doctor`.

### Workspace Skill
To scope the skill to a single repository, place it under `<workspace-root>/.agents/skills/game-mod-doctor/`.

## Quick Start (Windows PowerShell)

Requires **Windows** and **Python 3.13+** (`py -3`). Always pass `-B` to avoid writing `__pycache__` into the skill folder.

```powershell
$doctor = Join-Path $env:USERPROFILE '.gemini\config\skills\game-mod-doctor\scripts\doctor.py'

# 1. Discover installed Steam games
py -3 -B $doctor discover

# 2. Read-only scan (diagnose dependencies, load order, and latest logs)
py -3 -B $doctor scan --game 'tmodloader'

# 3. Offline malware / trojan audit for an installed game or a downloaded archive
py -3 -B $doctor audit --game 'sts'
py -3 -B $doctor audit --path 'D:\Downloads\new-mod.zip'

# 4. Preview and apply a reversible change, or restore a previous transaction
$preview = py -3 -B $doctor plan --game 'kenshi' --before 'Base.mod' 'Patch.mod' | ConvertFrom-Json
if ($LASTEXITCODE -eq 0) {
    py -3 -B $doctor apply --game 'kenshi' --before 'Base.mod' 'Patch.mod' --confirm $preview.digest
}
py -3 -B $doctor history --game 'kenshi'
```

## Project Structure

```text
game-mod-doctor/
├── SKILL.md                  # Main Antigravity skill manifest & workflow guide
├── references/
│   ├── diagnosis.md          # Evidence, log analysis & local rules reference
│   ├── repair.md             # Transactional plan/apply/restore & bisect reference
│   ├── security.md           # Static malware audit, VirusTotal hash & RE escalation guide
│   └── games/                # 15 dedicated per-game reference guides
└── scripts/
    ├── doctor.py             # CLI entrypoint (UTF-8 JSON stdout)
    ├── discovery.py          # Multi-library Steam & Windows folder discovery
    ├── diagnostics.py        # Dependency, version, duplicate & asset-overlap checks
    ├── load_order.py         # Deterministic topological sorting & bisect closure
    ├── logs.py               # Bounded, secret-redacted log analyzer
    ├── security.py           # Offline multi-carrier static security auditor
    ├── recovery.py           # Hash-checked transactional apply & rollback engine
    ├── patches.py            # Standalone XML / Content Patcher patch generator
    ├── knowledge.py          # Version-scoped local rules & history store
    ├── models.py             # Shared data contracts
    └── adapters/             # 15 dedicated game adapters + generic fallback
```

## Safety & Privacy Boundaries

- **Read-only by default**: `discover`, `scan`, and `audit` never modify game configs or saves.
- **No silent mutations**: `apply` refuses to run without an exact `plan` digest, active game/manager process check, and unchanged file fingerprints.
- **Offline & private**: Static security audits never upload local files, logs, or Steam IDs to any third-party service.
