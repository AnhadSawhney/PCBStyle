# Scratch Directory

This directory is reserved for transient inspection scripts, one-off audit scripts, and intermediate test outputs generated during active engineering work.

---

## Subdirectories

- **`scripts/`**: One-off Python scripts used to inspect KiCad schematics, verify footprint 3D model paths, check net label connections, audit project files, and perform bulk formatting edits.
- **`reports_and_nets/`**: Intermediate netlist exports (`.net`), temporary schematic renders (`.png`), and baseline schematic backups used during refactoring.

---

## Guidelines for Agents
- If you write a temporary script to test, inspect, or automate a change, store it in `scratch/scripts/`.
- If you generate intermediate netlists or scratch renders, store them in `scratch/reports_and_nets/`.
- **Never dump scratch scripts or intermediate files in the repository root directory!**
