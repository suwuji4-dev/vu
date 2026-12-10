# What a saved copy or a code diff preserves

These examples use real SQLite, Git and CPython entry points. Use Python 3.13+ for the full set and an installed Git for the alignment example. Run the commands from the repository root. They create and remove their own temporary fixtures.

## SQLite snapshots

```sh
python -B examples/sqlite-snapshots/probe.py
python -B examples/sqlite-snapshots/replay.py
```

In SQLite 3.50.4, all four copies after a commit passed `integrity_check`. A fresh-reader backup and `VACUUM INTO` saw the newly committed data. A copy of the main file without the WAL, and a backup from a deliberately pinned reader, both held the earlier contents. The pinned reader held that view by design. A main-file-only copy happened to agree in that schedule. After a checkpoint the main file had caught up.

That result prompted an additional test. In one-page backup steps, a second connection committed a change after the first page. The unpinned backup finished with the new value, and the pinned backup retained its initial view. Choose the reader state explicitly when you need a particular revision.

The probe also builds a small database with free pages. `VACUUM INTO` produced 24,576 bytes, compared with 155,648 bytes for a direct backup. A backup followed by in-place `VACUUM` had the same compact size and retained the same logical values, but changed row addresses in the unindexed table without an explicit integer key. The replay changes the comparison from size alone to size plus row identity. This is a tested fixture, and the implicit row-address result is not a general schema contract. [Online backup API](https://sqlite.org/c3ref/backup_finish.html) · [WAL](https://sqlite.org/wal.html) · [SQLite 3.50.4 copy path](https://github.com/sqlite/sqlite/blob/version-3.50.4/src/insert.c#L3277-L3295)

## Git diff and Python task identity

```sh
python -B examples/change-alignment/probe.py > alignment.json
python -B examples/change-alignment/evaluate.py alignment.json
```

Use a shell that writes UTF-8 for the redirected JSON, such as PowerShell 7. The probe reads tagged CPython source files over HTTPS as data. It compares four Git algorithms, applies each nonempty patch, checks target bytes, and finds identical declaration lines that the algorithms disagree about marking as edited.

Across ten release pairs and files, the only such public declaration in this sample was `asyncio.as_completed`. For the 3.12 to 3.13 change in `asyncio/tasks.py`, there were 203 displayed edit lines under minimal and 205 under Myers. Myers left both declaration lines out of the edit, while minimal marked each one. Minimal alone leads on displayed edit size, and both methods are on VU's frontier when declaration continuity also matters. All four patches applied to the same bytes, with four different stable patch IDs for that pair.

The candidate prompted a check of the actual caller. On CPython 3.14.7, both forms return the result 42. Asynchronous iteration yields the original Task supplied by the caller, enabling it to recover the associated request. Plain iteration yields a wrapper awaitable. The repository study covers selected Python files and measures no reader benefit. [Git diff options](https://git-scm.com/docs/diff-algorithm-option.html) · [JGit HistogramDiff design](https://eclipse.googlesource.com/jgit/jgit/+/b533a7293429258f34a6778a45a6c66dac55dc43) · [Caller request](https://github.com/python/cpython/issues/77714) · [Python 3.13 contract](https://docs.python.org/3.13/library/asyncio-task.html#asyncio.as_completed)

## CPython sequence matching

```sh
python -B examples/event-matching/probe.py
```

To include the optional GNU diff control, pass `--gnu-diff` and the path to that executable. The probe generates events with known identities and compares their visible labels, the matcher response and the hidden reference correspondence.

In 640 synthetic edit cases, 160 had identical labels despite an identity edit. There were 40 different pairings when arguments were reversed, including four cases whose matching totals stayed equal but whose correct identity counts differed. At the default `autojunk` threshold, one inserted line took a sample from 199 to 200 items. One direction matched zero and the reverse direction matched all 199 existing lines. Turning off the heuristic recovered the lines in both directions for this sample, at a measurable cost on longer repetitive inputs. Two stable markers divided a new two-insertion case into recognizable regions and recovered all 200 original correspondences.

The comparisons can help decide where to keep an explicit identity or add a stable anchor. An unchanged rendering or a high similarity score alone cannot establish correspondence when IDs are hidden. The corpus deliberately stresses repeated labels and is not an estimate of occurrence in real workloads. [CPython 3.14.7 implementation](https://github.com/python/cpython/blob/v3.14.7/Lib/difflib.py) · [SequenceMatcher documentation](https://docs.python.org/3.14/library/difflib.html#difflib.SequenceMatcher)
