# Continuous Obsidian History Export

**Language / Bahasa:** **English** · [Bahasa Indonesia](PANDUAN-RIWAYAT-OBSIDIAN.md)

The AI Harness panel can write a running work-history note into an Obsidian vault. The note combines live workspace status, cumulative session history from local OpenCode and Antigravity databases, a status legend, and token/cost/duration usage tables. It updates itself every 15 minutes once you start the exporter daemon.

For the step-by-step Indonesian user guide, see [`PANDUAN-RIWAYAT-OBSIDIAN.md`](./PANDUAN-RIWAYAT-OBSIDIAN.md). Installation and general safety notices are in [`../README.md`](../README.md) and [`../RECIPE.md`](../RECIPE.md).

## How data moves through the pipeline

Everything runs locally. Database reads open SQLite in read-only mode (`mode=ro`) and nothing is uploaded. The only external write is the target Markdown file you choose.

```mermaid
flowchart LR
  OC["OpenCode SQLite opencode.db opened mode=ro"] -->|"session_v2 and session_message rows"| E["riwayat_exporter.py collectors"]
  AG["Antigravity conversations db files and conversation_summaries.db opened mode=ro"] -->|"step_type 15 usage and summary metadata"| E
  REF["Reference token rates from usage_stats.py aligned with tokeneconomizer"] --> E
  CFG["Target path from export-target.txt resolved by harness.py or --target flag"] --> E
  OLD["Existing Markdown note on disk"] --> M["render_document and merge_history"]
  E --> M
  M -->|"upsert by session key, retain missing rows, keep unmarked rows"| W["Replace inner text of HARNESS marker blocks only"]
  M -->|"text outside markers kept byte-for-byte"| W
  W --> A["Write target.md.tmp then os.replace atomically"]
  A --> V["Markdown note inside Obsidian vault"]
  U["User manual notes outside markers"] --> V
  V --> O["Obsidian app opened via Obsidian URI or file explorer"]
```

Source files:

- Exporter: [`mods/harness-panel/scripts/riwayat_exporter.py`](../mods/harness-panel/scripts/riwayat_exporter.py)
- CLI wrapper, target-path resolver, and daemon lifecycle: `harness` command in [`mods/harness-panel/scripts/harness.py`](../mods/harness-panel/scripts/harness.py)
- Reference rates and usage aggregation shared with the `Penggunaan` sidebar view and `tokeneconomizer` conventions: `usage_stats.py` in `mods/harness-panel/scripts/`

## Target file resolution (`export-target.txt` and `--target`)

`harness riwayat-export start`, `once`, and `status` resolve the target file with `export_target_path()` in `harness.py`:

1. It reads `~/.config/herdr-app/harness/export-target.txt`.
2. It applies Python's `.read_text().strip()` to the whole file content and passes that single string to `Path(...).expanduser()`.
3. If the file is missing or becomes empty after `.strip()`, it falls back to `Path.home() / "Riwayat_Kerja_Mas_Wawan.md"` (`~/Riwayat_Kerja_Mas_Wawan.md`).

Format rule for `export-target.txt`: put **one absolute path** in the file and nothing else, for example:

```text
~/VaultKu/0-RIWAYAT_AI_HARNESS/Riwayat_Kerja_Mas_Wawan.md
```

(An absolute path like `/home/<user>/VaultKu/0-RIWAYAT_AI_HARNESS/Riwayat_Kerja_Mas_Wawan.md` is even clearer than `~` because no daemon working directory is involved.) Do **not** add a second line, a label such as `target:`, or quotes around the path; `.strip()` only removes whitespace at both ends, so anything else becomes part of the file or directory name.

Two practical consequences:

- The running exporter process receives its path once at launch (`--target` passed to `riwayat_exporter.py`; `TARGET_FILE` is a module-level global). Editing `export-target.txt` alone does not redirect a daemon that is already running. Restart it with `harness riwayat-export start` to pick up the new path.
- The exporter calls `TARGET_FILE.parent.mkdir(parents=True, exist_ok=True)`. If you mistype a folder name, it will create that folder and write a brand-new note there instead of failing. Always check the target path before running `once` or restarting the daemon.

The `harness riwayat-export` wrapper itself only accepts `{start, stop, once, status}` (`usage: harness riwayat-export [-h] {start,stop,once,status}`, verified against `harness.py`'s parser). If you want to test a custom target path directly without changing `export-target.txt` and without touching your vault note, call `riwayat_exporter.py` yourself:

```bash
python3 ~/.config/herdr-app/mods/harness-panel/scripts/riwayat_exporter.py \
  --once \
  --target /tmp/riwayat-tes.md
```

`--target` on the Python script also accepts `~` (it applies `Path(args.target).expanduser()`).

## Daemon lifecycle, schedule, and health checks

### `harness riwayat-export` subcommands

All four subcommands exist in `harness.py`:

| Command | What it does |
|---|---|
| `harness riwayat-export start` | Kills any existing `hc` terminals labeled `harness.riwayat_export=1` (so this doubles as the official restart after editing `riwayat_exporter.py` or changing `export-target.txt`), then runs `hc run --bg --no-parent --keep --name harness-riwayat-export --label harness.riwayat_export=1 --cwd $HOME python3 <riwayat_exporter.py> --target <resolved_target>`. Waits ~2.5 s and returns JSON with `ok: true` when the daemon is running and the target file exists. |
| `harness riwayat-export once` | Runs `riwayat_exporter.py --once --target <resolved_target>` right now and prints one combined JSON object (`ok: true` plus `file`, `size`, `history_entries`, `history_earliest`, `history_oc`, `history_agy` and live daemon `status` fields). Safe to run repeatedly; it upserts and does not wipe rows. Writes to the resolved target file. |
| `harness riwayat-export status` | Read-only status check. Prints JSON with `running` (boolean), `addresses` (terminal IDs like `["t41"]`), `heartbeat_age_sec`, `target_file`, `file_exists`, `file_size_bytes`, `file_age_sec`, and `interval_minutes` (`15`). |
| `harness riwayat-export stop` | Kills `hc` terminals labeled `harness.riwayat_export=1` to stop the background exporter. Does not delete the Markdown note. |

`status` considers the daemon `running` only when both are true:

1. A live `hc` terminal carries label `harness.riwayat_export=1`.
2. The heartbeat file `~/.config/herdr-app/harness/.riwayat-export-heartbeat` exists and its age is under **40 seconds**.

The daemon loop touches that heartbeat roughly every 2 seconds. If the terminal died or the process hung, the heartbeat grows stale and `running` turns `false`.

### Schedule and direct script flags

Default interval is `INTERVAL_SEC = 15 * 60` (900 seconds). When started with that interval, the loop:

1. Runs `write_once()` immediately on startup.
2. Sleeps until the next wall-clock quarter-hour boundary (`next_boundary_ts`): `:00`, `:15`, `:30`, or `:45` local time.

So automatic writes land on the quarter hours, not 15 minutes after an arbitrary start time. If you pass a custom `--interval` (only via the Python script directly), the loop sleeps `interval` seconds after each write instead of using quarter-hour boundaries. Errors raised inside a background `write_once()` are appended to `~/.config/herdr-app/harness/riwayat-export.error.log` without crashing the loop.

Direct CLI of `riwayat_exporter.py`:

- `--once`: run one cycle, write the file, print exactly one JSON summary to stdout, and exit.
- `--target PATH`: override the output file (`default` on the Python script is `default_target_file()`, which checks `export-target.txt` then falls back to `~/Riwayat_Kerja_Mas_Wawan.md`).
- `--interval SEC`: loop sleep interval in seconds (default `900`).
- `--max-cycles N`: stop after `N` cycles (`0` means unlimited; useful for testing).

After editing `riwayat_exporter.py` itself, restart the daemon so the new code is loaded:

```bash
harness riwayat-export start
harness riwayat-export status
```

## What you see in Obsidian

### Frontmatter and info callout

The canonical frontmatter created on a new file has three keys:

```yaml
---
tags: [ai-harness, riwayat-kerja, penggunaan, otomatis]
updated: "2026-12-31T15:00:00+0700"
file: "Riwayat_Kerja_Mas_Wawan.md"
---
```

On subsequent writes to a file that already has markers, `upsert_frontmatter` updates `updated:` (ISO local time with timezone offset) and `file:` (target filename, or inserts those lines if missing) inside the existing `---` block. Your `tags:` list and any other YAML keys you add yourself are left intact. If an existing file has no YAML frontmatter at all, a fresh canonical frontmatter block is prepended above it.

The top of the note (`INTRO` block) holds `# Riwayat Kerja & Penggunaan — Mas Wawan` and an Obsidian callout `> [!info] Tanggal & Waktu Update Terakhir` showing:

- Date and time of the last update in WIB and ISO local time.
- Next scheduled automatic update slot (`:00`, `:15`, `:30`, `:45`).
- Data sources (`OpenCode` and `Antigravity` local logs).
- Earliest stored session start time (`history_earliest` in WIB) and total stored session count, split into OpenCode and Antigravity (plus "lainnya" only if other keys ever appear).
- A short reminder that history is cumulative and manual notes belong outside `HARNESS:` marker blocks.

### The seven marker block pairs

Markers have exact syntax `<!-- HARNESS:NAME:BEGIN -->` and `<!-- HARNESS:NAME:END -->` (spaces around `HARNESS` and the name; `replace_block` matches with regex `<!--\s*HARNESS:{name}:BEGIN\s*-->(.*?)<!--\s*HARNESS:{name}:END\s*-->`).

| Marker name | Exact pair | Contents |
|---|---|---|
| `INTRO` | `<!-- HARNESS:INTRO:BEGIN -->` … `<!-- HARNESS:INTRO:END -->` | Title H1 and `> [!info]` update/earliest/count callout |
| `STATUS` | `<!-- HARNESS:STATUS:BEGIN -->` … `<!-- HARNESS:STATUS:END -->` | `## Ringkasan Status`: live counts of coordinators/workers by status (`working`, `antri`, `idle`, `blocked`, `done`, `error`) |
| `LIVE` | `<!-- HARNESS:LIVE:BEGIN -->` … `<!-- HARNESS:LIVE:END -->` | `## Tabel Riwayat Kerja Semua Workspace`: currently live agents (`Proyek (Workspace)`, `Peran`, `Agent / Alias`, `Tugas yang Dikerjakan`, `Status`, `Direktori Kerja`) |
| `HISTORY` | `<!-- HARNESS:HISTORY:BEGIN -->` … `<!-- HARNESS:HISTORY:END -->` | `## Riwayat Kerja Berkelanjutan — Kronologis Sesi`: the cumulative 9-column session table plus a `> [!note]` note on how upsert and retention work |
| `LEGEND` | `<!-- HARNESS:LEGEND:BEGIN -->` … `<!-- HARNESS:LEGEND:END -->` | `## Tabel Legenda Indikator Status`: meaning of the 6 status badges (`🟡` working, `🔵` antri ≤90 detik, `⚪` idle, `🟠` blocked, `🟢` done, `🔴` error) |
| `USAGE` | `<!-- HARNESS:USAGE:BEGIN -->` … `<!-- HARNESS:USAGE:END -->` | `## Penggunaan Token, Biaya, dan Waktu` with `### Tabel Total Penggunaan Seluruh Proyek` (OpenCode vs Antigravity token and cost rows plus a `> [!info]` callout about OpenCode Console coverage), `### Tabel Penggunaan per Proyek`, and `### Tabel Keterangan Metrik Penggunaan` |
| `FOOTER` | `<!-- HARNESS:FOOTER:BEGIN -->` … `<!-- HARNESS:FOOTER:END -->` | Horizontal rule and italic maintenance note about 15-minute updates, non-deleting upsert, and `stop`/`once` commands |

`USAGE` (per-project and total token/cost/time summaries) is deliberately separate from `HISTORY` (chronological session rows), so summary aggregation never rewrites or reorders your history table.

### The 9 columns of the history table

Header row (literal in `HISTORY_HEADER`):

```markdown
| Mulai (WIB) | ID Sesi | Judul / Tugas | Proyek | Folder | Agent / Model | Durasi Aktif | Token (rincian bucket) | Biaya |
```

| # | Column | Meaning |
|---|---|---|
| 1 | `Mulai (WIB)` | Starts with hidden HTML comment `<!--rk <KEY> <START_MS>-->`, followed by session start `YYYY-MM-DD HH:MM` in WIB. `KEY` is `oc:<session_id>` for OpenCode or `agy:<conversation_id>` for Antigravity; `START_MS` is integer Unix epoch milliseconds. The comment is how rows are matched on upsert. |
| 2 | `ID Sesi` | Source badge plus shortened ID in code spans, e.g. `` `OC` `ses_1a2b3c4d5e6f…` `` (first 12 chars `ses_` + 8 hex digits + `…`) or `` `AGY` `a1b2c3d4` `` (first 8 chars of conversation ID). |
| 3 | `Judul / Tugas` | Session title from DB (`title`, falling back to `slug` for OpenCode, or `(tanpa judul)`), pipe-escaped and capped at 140 characters. |
| 4 | `Proyek` | Bold basename of the session's working folder, or `-` when empty. |
| 5 | `Folder` | Working directory path (`directory` from `session_v2` or project `worktree` fallback for OpenCode; folder metadata from `conversation_summaries.db` for Antigravity). |
| 6 | `Agent / Model` | For OpenCode, `<agent> · <model_id>` (agent defaults to `build`); for Antigravity, the agent name from summaries. Capped at 70 characters. |
| 7 | `Durasi Aktif` | Active model-work duration (`active_ms`), formatted compactly (hours/minutes). It sums model turn durations and excludes time spent waiting for you to type. |
| 8 | `Token (rincian bucket)` | First line is the exact integer total in bold (`fmt_int`); a `<br>` line lists non-zero buckets in short units: `in` (input), `out` (output), `cache-baca` (cache read), `cache-tulis` (cache write), `nalar` (reasoning). Total = `input + output + reasoning + cache_read + cache_write` from the five stored bucket fields. |
| 9 | `Biaya` | OpenCode rows show `$X native` (from `session_v2.cost`). Antigravity rows show `≈$Y estimasi` (reference-rate estimate; `≈` and `estimasi` mark it as an estimate). |

Zero token buckets are omitted from the `<br>` breakdown, so Antigravity rows normally show `in`, `out`, and `cache-baca` (Antigravity's exporter record sets `reasoning` and `cache_write` to `0` because thinking tokens are already part of `output`).

## Upsert, retention, and legacy migration rules

### Steady state (file already contains `HARNESS:` markers)

When any `HARNESS:...:BEGIN` marker is present in the file, `render_document` takes the incremental path:

1. `upsert_frontmatter` updates `updated` and `file` in place, keeping other YAML lines.
2. For each block in `BLOCK_ORDER` (`INTRO`, `STATUS`, `LIVE`, `HISTORY`, `LEGEND`, `USAGE`, `FOOTER`), `replace_block` swaps only the inner text between its matching `BEGIN` and `END` markers. A non-`HISTORY` block that you intentionally deleted from the file is not re-inserted; a missing `HISTORY` block is inserted right before `LEGEND` (or before `FOOTER` if `LEGEND` is absent).
3. Everything outside those marker pairs is copied byte-for-byte. Headings, paragraphs, links, embeds, Dataview queries, and checklists you write outside markers stay untouched on every 15-minute pass.

Inside `HISTORY`, `merge_history` builds the row list from three sources:

- **Fresh DB rows**, deduplicated by `key` (`oc:<session_id>` or `agy:<conversation_id>`). Existing stored rows with the same `key` are updated in place (new title, latest token totals, duration, cost), so a session that grew since last quarter hour shows fresh numbers and never appears twice.
- **Previously stored rows with `<!--rk KEY START_MS-->` whose `key` is no longer in the fresh DB scan.** These are retained on purpose. Deleting or vacuuming old sessions from OpenCode or Antigravity's local database does not erase them from your history note. (They are only removed if you delete the row in Obsidian yourself, or if you delete or wipe the whole file.)
- **Unmarked rows** inside `HISTORY` (lines starting with `|`, excluding the header and separator row, that lack a `<!--rk ...-->` marker). They are kept defensively with a synthetic key `orphan:<md5[:12]>` computed from the row text (so identical orphan text is deduplicated, and different orphan lines survive) and sorted by a parsed `YYYY-MM-DD HH:MM` timestamp from the line (`0` if none).

All rows are sorted ascending by `(start_ms, key)`, so the oldest session comes first.

### Legacy migration (file has no `HARNESS:` markers at all)

On the first write to an existing unmarked file, `assemble_canonical` builds a clean canonical note: new frontmatter, all 7 wrapped blocks in canonical order, and then a section outside every marker named `## Catatan Manual / Tambahan (Dipertahankan dari Berkas Lama)`.

How old sections are placed there (`extract_unknown_sections`):

- H2 sections (`## ...`) whose title starts with one of `KNOWN_H2_PREFIXES` (`Ringkasan Status`, `Tabel Riwayat Kerja Semua Workspace`, `Tabel Legenda`, `Penggunaan Token`) are treated as old generated sections and replaced by their canonical equivalents.
- Other H2 sections (your own manual `## ...` headings) are moved intact into `Catatan Manual / Tambahan`, cut off before the last `---` footer line if one exists.

Honest caveat: this one-time migration preserves unrecognized H2 text sections, but it does not parse rows out of an old unmarked legacy history table into `HISTORY`. On a legacy file, `HISTORY` starts from a fresh DB scan plus future merges. If you have an old hand-made table you want kept as data, copy it below the markers or into your own section under `Catatan Manual` before running the first export (or let the exporter run and then move it outside the markers).

### Atomic file write

Each write serializes the complete Markdown string, writes it to `<filename>.tmp` in the same folder, and calls `os.replace(tmp, TARGET_FILE)`. Obsidian's file watcher therefore sees an atomic rename rather than a half-written file. The `.tmp` suffix also matches common `.gitignore` patterns for temporary files (this repo ignores `*.tmp`).

## Token buckets, active time, and cost numbers

### Data sources read

- **OpenCode**: `~/.local/share/opencode/opencode.db` opened via `file:...?mode=ro`. Reads `session_v2` (`id`, `slug`, `title`, `directory` with `project.worktree` fallback, `agent`, `model` parsed for model ID, `parent_id`, `time_created`, `time_updated`, `cost`, `tokens_input`, `tokens_output`, `tokens_reasoning`, `tokens_cache_read`, `tokens_cache_write`) and `session_message` for active duration (`type='assistant'`, summing positive `coalesce(completed, time_updated) - coalesce(created, time_created)` durations) plus per-model token buckets (deduplicated by message ID) for the OpenCode reference cost.
- **Antigravity**: `~/.gemini/antigravity-cli/conversations/*.db` (`steps` with `step_type=15`, reading start timestamp from field 1, end timestamp from field 6, and token usage from field 9 subfields: input = subfield 2, cache read = subfield 5, output = subfield 3) plus `~/.gemini/antigravity-cli/conversation_summaries.db` for title, agent, folder, and last-modified metadata. Step durations between `0` and `3,600,000` ms are summed into `active_ms`, and conversations with no positive timestamp are skipped.
- **Claude Code is not read** by this exporter (Claude stores logs in `~/.claude/projects/**/*.jsonl`, which this exporter does not parse), matching the limits of `Penggunaan` in the sidebar.

### Reference rates and why `$` differs between sources

Antigravity is billed to users as a subscription quota, not per-token API invoices. To give a comparable dollar figure anyway, `usage_stats.py` defines reference API-equivalent constants (aligned with vendor reference rates used by `tokeneconomizer`):

- `AGY_REF_IN = 2.0` USD per 1,000,000 input tokens
- `AGY_REF_CR = 0.10` USD per 1,000,000 cache-read tokens
- `AGY_REF_OUT = 10.0` USD per 1,000,000 output tokens (includes thinking in Antigravity's `output` bucket)

Formula per Antigravity session:

`cost_est = (input * 2.0 + cache_read * 0.10 + output * 10.0) / 1_000_000`

This figure is labeled `estimasi` (and `≈` in the cell). It is an opportunity-cost comparison against public API list prices, not a charge on your credit card. Antigravity records in this exporter have `cost_native = 0.0`.

OpenCode gets the same treatment since the 2027-01-02 fix. `usage_stats.py` keeps an `OC_REF_RATES` table of per-model USD-per-million-token rates snapshotted from `https://models.dev/api.json`, the price catalog OpenCode itself uses for the dollar figures in OpenCode Console:

- `opencode-go/kimi-k3.2-flash`: input `$0.30`, output `$1.20`, cache read `$0.006`, cache write `$0.30`
- `opencode-go/kimi-k3`: input `$3.00`, output `$15.00`, cache read `$0.30`, cache write `$3.00`
- free-tier models (`opencode/crux-alpha-free`, `opencode/mimo-v2.6-flash-free`, and friends): all zero

Per-session OpenCode cost sums the assistant messages (deduplicated by message ID) bucket by bucket, prices reasoning at the output rate, and prices any positive remainder between the `session_v2` summary columns and the summed messages at the dominant model's rates, so the session rows and the `USAGE` total stay in step. Models missing from the table keep their tokens in the totals and are surfaced through `totals["oc_models_without_rate"]`, which the `USAGE` block turns into a warning callout instead of quietly counting them at `$0`.

This is why the OpenCode Console dollar figure and this export agree. When the Console showed `$4.73` for the account, the local reference cost computed from the same models.dev rates came out the same to within cents — the value only moves as live sessions add tokens. Native cost stays `$0.00` on OpenCode Go because the subscription is not billed per token; the reference figure is a price comparison, not an extra invoice on top of the plan.

The token counts can still differ, and the callout under the totals table says why: local OpenCode data starts at the first stored session (31 December 2026 on this machine), while the Console covers the account's billing period, any other machines on the account, and in-flight server-side requests. A Console total such as 178.2M tokens against a smaller local figure is mostly extra cache-read tokens, which is why the dollar totals match even when the token totals do not.

In `USAGE` tables, `Biaya Native ($) dari Provider` sums provider-reported native cost. `Estimasi Referensi OpenCode ($)` and `Estimasi Referensi Antigravity ($)` are kept apart, `Total Estimasi Referensi ($)` adds the two, and `Total Biaya ($) (Native + Estimasi Referensi)` is native plus that total. The token rows follow the same split: `Total Token Gabungan (OpenCode + Antigravity)` equals `Total Token OpenCode` + `Total Token Antigravity`, with per-bucket rows under the OpenCode heading and conversation counts under the Antigravity heading.

### Small rounding differences between tables and rows

If you add numbers with a calculator, totals and column rows can differ by tiny amounts because different formatters are used:

- `fmt_usd` prints `$0.00` for zero, 4 decimals below `$1` (`$0.0123`), 3 decimals below `$100` (`$1.234`), and 2 decimals at `$100` and above (`$123.45`).
- Token cells show an exact integer for the bold total, but use short abbreviations (`rb`, `jt`, `M` style units from `fmt_compact`) for the individual bucket breakdown.
- `USAGE` `Biaya Total` in the per-project and total tables is computed from unrounded floats and then formatted, whereas the history rows are formatted individually; summing already-rounded row strings can differ by a fraction of a cent.
- History row durations use compact minute-level formatting (`fmt_dur_short`), while `USAGE` summary durations use day/hour/minute formatting (`fmt_dur`). Also note `USAGE` aggregates across sessions known to `usage_stats.py`, which is separate from any retained rows kept in `HISTORY` whose source DB rows have since disappeared.

## Opening from Obsidian URI and moving vaults safely

### Obsidian URI format

Use the `obsidian://open` URI with the **vault name** (not a filesystem path) and the **vault-relative file path without `.md`**, URL-encoded (`/` becomes `%2F`):

```text
obsidian://open?vault=<nama-vault>&file=0-RIWAYAT_AI_HARNESS%2FRiwayat_Kerja_Mas_Wawan
```

For example, on the author's machine the vault is named `obsidian-ekacs` and the note sits at `0-RIWAYAT_AI_HARNESS/Riwayat_Kerja_Mas_Wawan.md` (local path `~/Github/obsidian-ekacs/0-RIWAYAT_AI_HARNESS/Riwayat_Kerja_Mas_Wawan.md`), giving:

```text
obsidian://open?vault=obsidian-ekacs&file=0-RIWAYAT_AI_HARNESS%2FRiwayat_Kerja_Mas_Wawan
```

To generate a correct URI for any vault and target file without hand-encoding spaces, run this read-only Python snippet:

```bash
python3 - <<'PY'
from pathlib import Path
from urllib.parse import quote

vault_dir = Path.home() / "VaultKu"   # absolute path to the vault folder
note_file = vault_dir / "0-RIWAYAT_AI_HARNESS" / "Riwayat_Kerja_Mas_Wawan.md"
rel_no_ext = str(note_file.relative_to(vault_dir).with_suffix(""))
print(f"obsidian://open?vault={quote(vault_dir.name)}&file={quote(rel_no_ext)}")
PY
```

Open the printed URI with your OS opener (for example `xdg-open "<uri>"` on Linux or `open "<uri>"` on macOS) or paste it into a browser address bar.

### Moving export to a different file or vault

1. Choose the new absolute path and check it points inside the intended vault folder (use the snippet above or `ls` the vault folder first).
2. Stop the current exporter so it cannot keep writing to the old file while you switch:

   ```bash
   harness riwayat-export stop
   ```

3. Write the new absolute path as the only content of `~/.config/herdr-app/harness/export-target.txt`:

   ```bash
   mkdir -p "$HOME/.config/herdr-app/harness"
   printf '%s\n' "$HOME/VaultKu/0-RIWAYAT_AI_HARNESS/Riwayat_Kerja_Mas_Wawan.md" \
     > "$HOME/.config/herdr-app/harness/export-target.txt"
   ```

4. Test the write and inspect the summary JSON (this writes to the new target, which is why you verified the path first):

   ```bash
   harness riwayat-export once
   ```

   Check `file` in the JSON equals your new path and `history_entries` is plausible.
5. Start the background daemon on the new target and confirm status:

   ```bash
   harness riwayat-export start
   harness riwayat-export status
   ```

Your old note at the previous path is left untouched by `stop` and by the move. If you want its accumulated retained rows (rows whose sessions were already deleted from the DB) to continue in the new file, copy that old note to the new path before running `once`, so the exporter merges into it instead of starting an empty table. Just make sure it is outside markers for any custom text you want to keep.

## Blocks from other tools on the same note

The exporter only rewrites the inner text of its own `<!-- HARNESS:<NAME>:BEGIN -->` and `<!-- HARNESS:<NAME>:END -->` pairs (and inserts `HISTORY` before `LEGEND` if `HISTORY` is missing). Every byte outside those pairs is left untouched, including blocks managed by separate tools on the same note.

For example, a local Herdr TUI live-status helper may maintain `<!-- HERDR_TUI:STATUS:BEGIN --> ... <!-- HERDR_TUI:STATUS:END -->` (a `## Status Live Herdr TUI` section) on the same Markdown file. Because that block sits outside `HARNESS:*` pairs, `riwayat_exporter.py` never modifies or deletes it. On this machine that block is refreshed every 60 seconds by the systemd user timer `herdr-tui-riwayat.timer` (running `tui_riwayat_status.py`); the two writers each touch only their own marker pair, so one run can never erase the other's block. Place any custom or external block either above `<!-- HARNESS:INTRO:BEGIN -->` or below `<!-- HARNESS:FOOTER:END -->`, and never put non-`HARNESS` markers inside a `HARNESS:*` pair.

## Limits at a glance

- Records session metadata (start time, title, project/folder, agent/model, active duration, token buckets, cost), not full chat transcripts. Read OpenCode or Antigravity themselves when you need the conversation body.
- Tracks OpenCode and Antigravity only. Claude Code and other CLI tools are not scanned by this exporter.
- Only live status (`STATUS`, `LIVE`) reflects current `herdr-app` state; `HISTORY` comes from the two local CLI databases plus retained prior rows.
- Retention is permanent unless you edit the note yourself: a session deleted from the local DB stays listed in the note, which is what most people want for a work log, but means deleted junk sessions also stay listed until removed by hand.
- Antigravity `$` values are reference-rate estimates for subscription quota, and OpenCode `$0.00 native` can appear on subscription models. Neither column should be read as an exact credit-card bill.
