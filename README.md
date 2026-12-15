# tmux

One of this fork's main goals is to **make tmux behave identically to
[Xfce Terminal](https://github.com/Terrydaktal/xfce4-terminal) running
without tmux**. You should be able to scroll, select text and copy it the
same way whether you started a program directly or inside a tmux session.

The two forks share the work. **Xfce Terminal handles the gesture; tmux
keeps track of the text in history.** For example, double-click a link in
a text pane and Xfce Terminal immediately selects the whole link using its
own word and link rules. When you scroll, it passes the exact highlighted
cells to tmux with `select-range`. Scroll the link out of view and back,
and the same text is still highlighted. If you're still holding the mouse
button, tmux extends the selection through history instead.

The [companion configuration](#configuration-and-installation) connects the
shortcuts to that behaviour. tmux uses the terminal's wheel distance, hides
the copy cursor while you browse and lets Ctrl+C copy without losing your
place. When you resize the window, it tracks the passage you're reading
even as lines wrap differently.

The other main goal is to let a desktop and a phone share a running
application while each keeps its own input, clipboard and display settings.

The comparison is with [upstream tmux 3.7c](https://github.com/tmux/tmux/tree/e476c1230b958df0cb12977517d24b3dc931375b)
at the revision in [FORK-BASE](FORK-BASE), not with a moving upstream branch.
The changes are in the native tmux source. The
executable still takes ordinary tmux commands; there is no launcher in front
of it. A **viewer** below means one attached tmux client, not a pane or a session.

## What changes compared with upstream?

The list is ordered by impact on daily use. **Config** means a binding or policy
in the [companion configuration](#configuration-and-installation), not a new
compiled default. **Integration** means the terminal, application or another
tool must participate. The last two sections cover changes to the repository
itself, including tests of behaviour supplied outside this fork.

[Scrollback](#1-scroll-back-without-losing-input-live-updates-or-your-place) |
[Selection](#2-keep-the-exact-text-you-selected-including-links-and-rectangles) |
[Clipboard](#3-send-copies-to-the-right-terminal-and-desktop-clipboard) |
[Leaving shared sessions](#4-let-one-viewer-leave-a-shared-program-without-closing-it-for-everyone) |
[History edits](#5-correct-text-or-styling-already-in-scrollback-without-replaying-the-screen) |
[Rendering](#6-render-colours-and-complete-frames-correctly-for-each-viewer) |
[Status](#7-report-who-controls-the-size-and-whether-the-config-needs-reloading) |
[Builds](#8-build-directly-from-source-and-identify-exactly-what-is-running) |
[Tests](#9-verify-the-fork-against-actual-terminals-and-shared-sessions)

### 1. Scroll back without losing input, live updates or your place

- **Type or paste to return to the application.** The new session option
  `scroll-on-input` leaves copy mode before processing the input, so the first
  character, arrow key or paste is not consumed just to dismiss history. It is
  off by default. Enable it with `set -g scroll-on-input on`.
- **Browse without accidentally jumping to the bottom.** Mouse events, focus
  changes, Shift+Page Up, Shift+Page Down and Ctrl+C with a selection bypass
  that automatic exit. Read-only viewers cannot trigger it.
- **See a progress line keep moving one wheel tick above the bottom.** In
  same-pane `copy-mode -e`, rows still visible from the live screen can update
  in place. Rewriting a timer now works even when history has not grown.
  Full-screen appends can also supply the last version of a row that just
  scrolled away. Older history stays put; the view does not follow the tail.
- **Redraw only what changed.** tmux compares cells, styling and wrap state,
  copies changed rows and redraws the affected span. It waits for synchronized
  output to finish, including the timeout path, rather than showing a partial
  frame. It does not rebuild the entire history on each write.
- **Keep snapshots stable when row positions are uncertain.** Automatic live
  updates pause during a selection, drag or marked search, in the alternate
  screen, outside the live overlap, or when the grids no longer line up.
  History trimming, removal and region scrolling invalidate old row coordinates
  even when the line count looks unchanged. Refreshing from the pane establishes
  a new alignment.
- **Keep the same passage at the top through a resize.** While scrolled back,
  tmux remembers a position in the logical wrapped text, not the copy cursor's
  screen row. It remaps that position across width and height changes, including
  several resizes in a row or a resize by another viewer. It bounds the cursor
  and viewport, retains the anchor when the screen temporarily outgrows history,
  and establishes a new one after deliberate scrolling. Live-bottom behaviour
  is unchanged.
- **Hide the stranded input cursor.** Passive scrolling, paging and delegated
  mouse selections hide the copy cursor without losing its coordinates.
  Keyboard cursor navigation or beginning a keyboard selection brings it back.
  Refreshing history does not. Leaving copy mode respects the application's
  own cursor visibility, including a cursor it deliberately hid.
- **Config:** Wheel bindings request a complete viewer repaint after movement
  to clear stale fragments during fast styled scrolling. When history grows,
  the next scroll can refresh the snapshot before moving, provided there is
  no selection and the history offsets are comparable. This is separate from
  the automatic in-place updates above. Shift+Page keys explicitly browse
  history even in a mouse-aware application.
- **XFCE integration:** A viewer can publish a wheel rate in tenths of a row.
  Fractions accumulate separately by direction and terminal, and are discarded
  on detach. Other viewers use five rows per notch in the companion config.

[Copy mode](window-copy.c) | [Input](server-client.c) | [Grid](grid.c) |
[Pane output](window.c) | [Synchronized output](screen-write.c) |
[Session option](options-table.c) | [Reading position](docs/reading-position.md)

### 2. Keep the exact text you selected, including links and rectangles

- **Start with the terminal's own selection.** The new copy-mode command
  `select-range [-bdrR] start-x start-y end-x end-y` lets a terminal hand
  tmux the cells it already highlighted. XFCE can select a word or whole URL
  immediately using its own rules, then transfer that exact range on scroll.
  tmux does not try to guess the word boundaries a second time.
- **Keep completed selections anchored to history.** A normal handoff neither
  scrolls nor starts a drag nor copies anything. The highlight can leave the
  screen, return and reach the bottom intact. The companion bindings let a
  further downward tick resume live output. Replacing or clearing a selection
  ends native ownership.
- **Use precise endpoints.** Coordinates are zero-based viewport cells, ordered
  top to bottom, with an exclusive end column in both vi and emacs modes.
  Column zero just below the screen includes the last newline. Empty, invalid
  or out-of-bounds ranges do not replace the existing selection.
  `#{selection_native}` identifies a handoff; `#{selection_present}` also
  recognises a one-cell native box whose stored corners coincide.
- **Continue a held drag beyond the screen.** With `send-keys -c` targeting the
  viewer, `select-range -d` takes over the held gesture. The timer scrolls at
  the top or bottom even when the pointer stands still. Moving inward, reaching
  the history boundary, releasing or losing the viewer stops the scroll.
  The gesture stays with its original pane and release skips ordinary drag-end
  bindings that could copy or exit.
- **Drag in either direction.** `-b` moves the beginning instead of the end;
  `-r` selects a rectangle and `-R` reverses its horizontal corners during a
  drag. The opposite corner stays fixed. A released box copies the columns
  between its stored corners, not between a corner and the cursor's later
  position. This also fixes ordinary tmux rectangles.
- **Copy what the text means, not how it was repainted.** Copy-mode redraws
  retain soft wraps when line numbers are absent. Short blank tails on
  unwrapped lines use terminal erase where supported, avoiding invented spaces
  at the right edge without changing real continuations. Highlighted cells
  retain their OSC 8 hyperlink identity.
- **Config:** Drag selects text, Ctrl+drag selects a box, double-click selects
  a word and triple-click a line. Release stops selection without copying.
  Ctrl+C explicitly copies and keeps the highlight and reading position.
  Mouse-aware applications retain their gestures. Opening or revealing a
  clicked path is the terminal's job.

[Selection behaviour](docs/terminal-selection.md) |
[Rectangular copying](docs/rectangular-selection.md) |
[Cell highlighting](screen.c) | [Right-edge drawing](tty-draw.c)

### 3. Send copies to the right terminal and desktop clipboard

- **An explicit copy goes to the selecting viewer.** With `scroll-on-input`
  and clipboard delivery enabled, `copy-pipe-no-clear` sends directly to
  that client. A pending redraw no longer suppresses the write. The pipe,
  paste-buffer flags and normal fallback still work, without sending a
  second clipboard write through the redraw path.
- **Application writes use the interacting viewer.** For a default or `c`
  clipboard write, tmux chooses the most recently active eligible viewer of
  that pane, skipping detached, suspended and read-only clients. This is an
  activity-based choice, not proof of which key caused the application to
  write. A popup can use its own client. Without a direct target, ordinary
  OSC 52 handling remains available.
- **Accept plain and narrowly wrapped OSC 52 writes.** With `set-clipboard on`
  and the opt-in viewer path, the fork recognises a single tmux-wrapped
  write terminated by BEL or ST, validates the selector and encoded data,
  then uses the same decoder and policy as a plain write. This does not
  grant wrapped clipboard reads or enable arbitrary terminal passthrough.
- **Keep the tmux buffer and desktop clipboard in step.** A direct application
  write also adds a paste buffer, emits the pane clipboard notification when
  applicable and can feed decoded bytes to `copy-command`. Helpers run
  asynchronously with the session's current display environment. At most
  eight application-copy helpers run at once; the limit does not block
  terminal delivery.
- **Recover desktop access after a phone-first start.** The attachment helper
  imports only nonempty `DISPLAY`, `WAYLAND_DISPLAY` and `XAUTHORITY` values
  from an owned client process. It quotes values for tmux, checks the client
  PID and session again on the specified socket and never starts a server.
  Attaching a phone without display variables does not erase desktop access.
- **Use the available desktop clipboard.** The text helper prefers
  `wl-copy --type text/plain` on Wayland, falls back to `xclip` with an X
  display and otherwise consumes stdin without guessing a display. Terminal
  capabilities and local permission policy still apply. This is not an image
  paste implementation.

[Clipboard handling](input.c) | [Delivery and hooks](docs/application-clipboard.md)

### 4. Let one viewer leave a shared program without closing it for everyone

- **Identify the exact viewer, not the last person to type.** The new
  `pane-viewer-quit` command lets a cooperating foreground application register
  its pane PID and a 32-character lowercase hexadecimal cookie with
  `pane-viewer-quit -r -t PANE COOKIE PID`. Registration returns `ready`.
  Each connection gets its own server-assigned viewer ID.
- **Keep the key and its origin together.** For a registered foreground pane
  using bracketed paste, tmux can deliver Enter, keypad Enter or Ctrl+C as
  one bracketed record containing the cookie, session ID, viewer ID and key
  kind. Another viewer typing between the key and the quit decision cannot
  take its place. Literal input, actual pastes, unregistered panes and
  synchronized-pane input do not use this conversion.
- **Let the program decide what counts as quitting.** It can still clear a
  draft, cancel work or submit text. Only when it would quit does it return
  the cookie and origin with `pane-viewer-quit -t PANE COOKIE SESSION_ID VIEWER_ID`.
  With another eligible viewer attached to a session containing the window,
  tmux detaches only the requester and replies
  `detached`. With one viewer it replies `last` and leaves shutdown to the
  program. It does not parse chat commands or impose an expiry timer.
- **Reject stale requests.** The pane process must still be in the foreground.
  A wrong cookie, an old connection ID, a mismatched session or a read-only
  requester cannot detach someone else. Respawning the pane clears registration.
- **Config and agent integration:** The companion bindings also support a
  separate editor handshake for Codex and Pi. They distinguish the actual
  foreground agent from a shell left in an agent-named session. The terminal
  must distinguish Ctrl+Shift+C from Ctrl+C for the desktop split to work.

| Companion shortcut | Behaviour with no tmux selection |
| --- | --- |
| Desktop Codex, Ctrl+C | Request Copy via Ctrl+Insert, not quit. |
| Other Codex viewers, Ctrl+C | Use the shifted action, including from a phone. |
| Codex or Pi, Ctrl+Shift+C | Send the requesting viewer's identity to a registered editor. It can clear a draft or detach. Older Codex falls back to detach; older Pi can receive its native clear key. |
| agy, Ctrl+C | Detach the requesting viewer, even the last one. |
| Pi, Ctrl+C or agy, Ctrl+Shift+C | Do not send a destructive interrupt. |
| Agent, Ctrl+Alt+C | Explicitly forward Ctrl+C instead of the usual shortcut policy. |

These bindings are not built-in key translations for every program. The
last-viewer shortcut policy and the native command's `last` reply are distinct.

[Command and input record](cmd-pane-viewer-quit.c) | [Pane input](window.c) |
[Respawn](spawn.c) | [Two-viewer tests](tests/test_viewer_quit.py)

### 5. Correct text or styling already in scrollback without replaying the screen

- **Repair an existing range in place.** The new command
  `repaint-pane-history -t PANE -w WIDTH -S NEGATIVE_OFFSET [-d DRIFT] -`
  replaces physical rows entirely above the live screen. A caller can correct
  old output without clearing the terminal, replaying a transcript, appending
  duplicates or moving the reader to the bottom.
- **Check the old text before writing.** Stdin contains alternating old and new
  lines, each newline-terminated, up to 8 MiB total. Old text matches plain
  `capture-pane` output ignoring trailing spaces. The offset counts back from
  the screen top. A search of up to 128 rows either way can compensate for
  intervening output; the default is an exact position. Exactly one range must
  match. A vanished pane, changed width, alternate screen, ambiguous match,
  incomplete pair or embedded NUL aborts the operation.
- **Validate every replacement first.** Each row starts with default styling
  and uses the pane's tab stops. Text, tabs, UTF-8 and SGR styling are accepted,
  not arbitrary terminal controls or text that wraps onto another row. tmux
  renders the entire replacement separately before changing history. Success
  reports the actual starting offset and row count.
- **Preserve history metadata.** Repaint keeps timestamps, soft wraps, prompt
  and output boundaries. On an unchanged text row it preserves hyperlink IDs
  for matching cells. It also updates a still-aligned copy-mode snapshot if
  the original text matches, keeps the selection and viewport, updates active
  search marks where possible and redraws only the visible intersection.

[Repaint implementation](cmd-repaint-pane-history.c) | [Command registration](cmd.c)

### 6. Render colours and complete frames correctly for each viewer

- **Keep indexed colours indexed.** On 256-colour terminals, indices 0 to 15
  use indexed SGR instead of being silently rewritten as legacy ANSI colours.
  For example, bold indexed cyan should not turn into bright cyan just because
  VTE has bold-is-bright enabled. Ordinary ANSI and low-colour fallback paths
  retain their existing behaviour.
- **Negotiate synchronized output per attachment.** A direct xterm-style VTE
  client with `SILKVTE_SYNC=1` and `VTE_VERSION` advertises the equivalent
  of `-T sync` for DEC mode 2026. A second client with the same `TERM` does
  not inherit that capability. The automatic hint is ignored inside tmux or
  GNU Screen and removed before the environment reaches the server or panes.
- **Know when startup colours are available.** `#{client_palette_ready}`
  returns 1 after a terminal has supplied both default foreground and background
  colours, 0 while either is missing, and no value for a non-terminal client.
  A workspace restorer can wait for actual replies rather than assume attachment
  alone is enough. The format neither sets colours nor delays application startup.
- **Config:** The companion profile advertises RGB, extended keys, clipboard
  and hyperlinks for xterm-style clients. It uses `tmux-256color`, indexed
  white on black for the desktop's default colour replies even on a phone-first
  start, CSI-u extended keys, a 10 ms escape time and no focus events.

[Colour output](tty.c) | [Client negotiation](tmux.c) | [Formats](format.c)

### 7. Report who controls the size and whether the config needs reloading

- **Identify the sizing viewer.** `#{window_size_client_pid}` reports the PID
  selected by the actual `window-size latest` calculation for that window.
  Equal terminal dimensions do not imply ownership. It respects eligibility,
  ignored clients, native fallback and `aggressive-resize`. It returns 0 when
  no single client controls the size, including other sizing policies.
  Querying the owner does not transfer control. All viewers still share one
  application size.
- **Detect changes to loaded files.** `#{config_changed}` compares the contents
  of tracked startup files, including files sourced during startup, with the
  bytes last parsed. A changed or missing file can report 1. Merely touching
  a file or restoring the original bytes does not require a reload. Sourcing
  an empty file updates its recorded contents too.
- **Recognise reloads through symlinks.** The same path or another path to the
  same file can update the stored fingerprint. A syntax error or a parse-only
  `source-file -n` does not replace it. The flag tracks parsed file contents,
  not whether every command succeeded or whether someone changed a live option
  by hand. It never reloads files automatically.
- **Bound the comparison.** The server records 64-bit FNV-1a fingerprints,
  not plaintext copies, for up to 64 regular files and 1 MiB in aggregate.
  Ordinary small startup files use the buffer parser; streams and oversized
  files retain the streaming parser. Later unrelated snippets are not added
  to the startup set. Queries share a result for up to one second.
- **XFCE integration:** The companion terminal can use the server flag and
  separate build checks to mark `tmux` yellow for an outdated client or
  unapplied config, red for an outdated server. Red takes precedence. Neither
  the colour decision nor the window decoration is implemented in tmux.
- **Config:** Generated directory-and-agent session titles show the running
  application and real directory once. They handle home itself, paths outside
  home, Pi's Greek letter, Codex activity and attention markers, outdated or
  restart-required labels and a return to Fish. Manually named sessions keep
  their name and descriptive title. This repository tests those formats;
  the templates live in the companion config.

[Size calculation](resize.c) | [Sizing examples](docs/active-sizing.md) |
[Configuration loading](cfg.c) | [Reload path](cmd-source-file.c) |
[Shared declarations](tmux.h) | [Manual](tmux.1)

### 8. Build directly from source and identify exactly what is running

- **Keep the upstream layout.** The fork edits the C files in place.
  [Makefile.am](Makefile.am) compiles both new commands and distributes the
  history/versioning tools and tests. [configure.ac](configure.ac) takes the
  generated build version, falling back to the tracked version template.
  Builds do not download upstream or apply a second set of patches.
- **Build the actual working tree.** Snapshots include tracked edits and new
  non-ignored files, omit deleted files and preserve symlinks without hashing
  their external targets. A NUL-delimited manifest, SHA-256 checksums and
  revision checks make the inputs inspectable. Unsafe manifest paths, missing
  provenance and a revision change during export are rejected.
- **Build in isolation and publish after success.** Each run gets a fresh
  release directory for generated files, logs, metadata and the executable.
  A failed compile does not replace the published binary. The publication
  step refuses to replace a regular file. Installation preflights all link
  destinations and recognises the former managed integration path.
- **Distinguish source history from rebuilds.** In `3.7c-fork0.8.19-2`,
  `3.7c` is upstream, `0` counts upstream ports, `8` counts deliberate
  whole-history rewrites, `19` counts first-parent commits after the base
  and `2` is the third build reservation for that commit. These are independent
  counters, not semantic version numbers. Commit 100 does not roll over.
- **Reserve build numbers per commit.** A new commit hash, including an
  amendment, starts at zero. Dirty edits and retries on the same commit
  advance the local sequence. Parallel builds share locked, atomically
  updated state. Separate machines have independent counters. Migration
  preserves older counters and attributes prior reservations only where
  there is evidence. Preserve the counter state when cleaning builds.
- **Keep provenance outside the public label.** Full commit, dirty state,
  source checksums, numeric build reservation and the executable's
  ELF build ID serve different purposes. The public version has no Git hash
  or dirty suffix. Git-free snapshots require matching source metadata.
  History seeds and their limitations are recorded in
  [FORK-HISTORY.json](FORK-HISTORY.json), not inferred anew on each build.
- **Export patches when needed.** Git history is the patch series. The
  upstream base, rather than a fork commit ID, anchors version counting, so
  replaying the series with new committer dates does not break the count.

[Native build](docs/native-build.md) | [Build identity](docs/build-identity.md) |
[Counter rules and migration](FORK-VERSIONING.md)

### 9. Verify the fork against actual terminals and shared sessions

- **Drive real processes through private PTYs.** The added test harness uses
  disposable home directories, XDG paths, sockets, applications and input
  recordings. It checks what the application receives as well as what the
  terminal displays. It waits for asynchronous updates instead of assuming
  that a quiet PTY means VTE finished drawing.
- **Compare desktop and phone rendering.** GTK/VTE runs under Xvfb. The VTE
  reader distinguishes retained text, the visible screen and soft-wrapped
  rows, including after saved lines are purged. A headless Java host runs
  pinned Termux emulator sources with small Android API substitutes.
- **Exercise real attachments.** Loopback Mosh fixtures can model packet
  loss, duplicates, outages and roaming. Tests cover reattachment, input,
  resizing, simultaneous viewers and returning to a remote shell while
  keeping the pane process alive. Other fixtures exercise real XFCE,
  offline Codex and Fish, plus synthetic application and reflow workloads.
- **Test the surrounding contracts without claiming them as binary features.**
  The suite checks native and legacy command forms, literal arguments and
  shell strings, create-or-attach, duplicate sessions, socket selection,
  clipboard permissions, hyperlink actions, title changes, agent shortcuts,
  installation, version history and repeatable patch replay.
- **Separate specifications from run results.** [verification.json](verification.json)
  indexes [feature contracts](verification/) with owners, expected behaviour,
  test references and manual limits. Tests check the inventory itself.
  Machine-specific evidence, generated source, release trees, local patch
  exports, Python environments, caches and coverage reports are excluded by
  [.gitignore](.gitignore). A contract is not a permanent claim that a test passed.

## Configuration and installation

For upstream instructions, see the [original GitHub guide](.github/UPSTREAM.md),
[plain-text README](README), [Japanese README](README.ja) and [manual](tmux.1).
The following is the fork's build path.

```text
tmux/
  README.md                        This fork comparison and setup guide
  *.c, *.h, cmd-parse.y, tmux.1    Native implementation, parser and manual
  autogen.sh, configure.ac, Makefile.am
  compat/, regress/, tools/, .github/   Upstream support files
  FORK-BASE, FORK-VERSION, FORK-HISTORY.json, FORK-VERSIONING.md
  scripts/                         Build, publication and clipboard helpers
  tmux-simple.conf                 Symlink into the separate config checkout
  docs/, verification.json, verification/
  tests/                           PTYs, workloads, integration tests
    oracles/                       VTE and Termux test hosts
  .python-version, pyproject.toml, uv.lock
  build/, artifacts/, patches/     Local outputs, not part of the source
```

### Build and install

Use a Git checkout with the upstream base in its history, Bash, Python 3,
GNU build utilities, a C compiler, make, Autoconf, Automake, pkg-config,
yacc/Bison and the ncurses and libevent development files.

```sh
scripts/build.sh
build/runtime/tmux -V
```

The binary works without the companion configuration. To try it on a private
socket without loading your normal config:

```sh
build/runtime/tmux -L fork-demo -f /dev/null new-session -s demo
```

For the integrated installation, first check the repository's
`tmux-simple.conf` symlink. Its tracked target is
`../../Dev/config/tmux/tmux.conf`, normally `~/Dev/config/tmux/tmux.conf`
when this checkout is in `~/repos/tmux`. The target and its sibling
`integration.conf` are maintained separately. With those files available:

```sh
scripts/link.sh
# Optional: install the companion user config and Fish integration too.
"$HOME/Dev/config/tmux/link.sh"
```

The first command links the native binary into `~/.local/bin` and both helpers
and `integration.conf` into `~/.local/libexec/tmux`. It does not install
`~/.tmux.conf`. The second command belongs to the config repository. Review
the bindings before enabling them: that profile disables the status line
and prefixes, replaces the root and copy-mode key tables, enables mouse input
and emacs-style copy mode, sets a 100,000-line history limit and uses
`window-size latest`. It hides the copy-position indicator, reverses selected
cells, uses a space to fill unused areas and keeps detached sessions alive.
It disables automatic renaming by pane escape sequences and does not keep
exited panes open. The config installer also migrates recognised old links
for the user config, XDG alias and Fish function without replacing unrelated files.
These are profile choices, not changes to the upstream defaults.

### Script reference

| Script | Input and output |
| --- | --- |
| [build.sh](scripts/build.sh) | Runs snapshot, build reservation, autoreconf, configure and make in order. Writes logs and `BUILD-SHA256SUMS` in `build/release.XXXXXX/`, then updates `build/runtime/tmux`. `JOBS`, `CFLAGS` and `BUILD_RUNTIME` override build settings. |
| [source-snapshot.sh](scripts/source-snapshot.sh) | Takes a destination. Copies the working tree or a Git-free bundle with `SOURCE-FILES`. Produces the manifest, `SOURCE-SHA256SUMS`, `SOURCE-VERSION` and `SOURCE-COMMIT`. |
| [source-version.sh](scripts/source-version.sh) | Prints source provenance, or the full commit with `--commit`. Does not reserve a build. |
| [build-version.sh](scripts/build-version.sh) | Reserves a build for the snapshot. Writes text and JSON source/build metadata, including `BUILD-VERSION` and numeric `BUILD-ID`. `BUILD_COUNTER_FILE` selects the shared counter and adjacent state and lock files. |
| [fork_version.py](scripts/fork_version.py) | Implements `source`, `reserve`, `history` and `rebase`, validates Git and exported identities, and can emit Cargo build metadata. Python is a build tool, not a tmux runtime dependency. |
| [bump-version.sh](scripts/bump-version.sh) | Records a completed `history` rewrite or `rebase --base COMMIT --upstream VERSION` in [FORK-VERSION](FORK-VERSION), the ledger and, for a port, the base. Does not rewrite Git history itself. |
| [link.sh](scripts/link.sh) | Validates the default runtime and integration files, refuses unrelated destinations and installs or migrates managed symlinks. A private `BUILD_RUNTIME` does not retarget this installer. |
| [attach-environment.sh](scripts/attach-environment.sh) | Takes `SOCKET CLIENT_PID SESSION_ID` from an attachment hook and updates the verified session's display environment on Linux. |
| [clipboard.sh](scripts/clipboard.sh) | Reads selected text from stdin and sends it to the available desktop clipboard tool. |

### Connect and inspect

These are standard tmux commands. `-A` reuses an existing session without
replacing its program. Detaching is different from killing the session.

```sh
tmux new-session -A -s work fish -l
tmux attach-session -t work
tmux list-sessions
tmux list-clients
tmux detach-client -s work
tmux kill-session -t work
```

Use `-S /absolute/path/server.sock` or `-L NAME` to choose a server.
The companion Fish function respects explicit sockets and inherited tmux
sessions. Otherwise it selects a private, owner-only `tmux-simple-UID/server.sock`
under the runtime directory, with login-runtime and temporary-directory
fallbacks. It refuses unsafe socket directories. SSH and Mosh can attach to
that same socket:

```sh
ssh -t HOST 'tmux -S /path/server.sock attach-session -t work'
mosh HOST -- tmux -S /path/server.sock attach-session -t work
```

The companion hooks can start the separate `tmux-mosh` monitor on creation
or attachment. This repository does not implement Mosh, phone installation,
connection inventory, workspace restoration or automatic agent session naming.

To compare the client on disk with the running server and inspect the fork's
extra status fields, target the same socket for each server query:

```sh
tmux -V
tmux display-message -p 'server=#{version} pid=#{pid} config_changed=#{config_changed}'
tmux list-clients -F '#{client_name} pid=#{client_pid} palette_ready=#{client_palette_ready}'
tmux list-windows -a -F '#{session_name}:#{window_index} size_owner=#{window_size_client_pid}'
tmux list-panes -a -F '#{pane_id} mode=#{pane_mode} native_selection=#{selection_native}'
```

An unavailable format can expand to an empty string on an older server.
Building, installing or attaching a new client **does not upgrade a running
server**. Reloading config with `tmux source-file ~/.tmux.conf` runs commands
in the current server; it does not replace its code. Plan a server replacement
separately. Session persistence is not a backup against process cleanup or reboot.

## Verification

Build first. [pyproject.toml](pyproject.toml), [uv.lock](uv.lock) and
[.python-version](.python-version) define the Python 3.12 test environment
with pytest and Ruff. The full integration suite also needs the companion
config, Java, Xvfb, system Python with GTK3/VTE, Fish and the relevant
external builds. Use a private display for desktop checks.

```sh
uv sync --locked --group dev
uv run python tests/oracles/prepare_termux.py
uv run pytest -q
shellcheck scripts/*.sh
shfmt -d scripts/*.sh
```

The preparation step downloads the pinned Termux v0.118.3 emulator sources
and licence, records their origin and source checksums, generates key constants
and compiles the test host under `build/termux/`. It does not install an APK.
Use `TEST_TMUX`, `TMUX_MOSH_ROOT`, `TEST_MOSH_CLIENT`, `TEST_MOSH_SERVER`,
`TEST_XFCE_TERMINAL`, `TEST_XFCE_LINKS` and `TEST_CODEX` to select external
paths for the relevant tests. The Node-based Pi workload takes `PI_TUI_MODULE`.
Physical phone gestures, Android keyboard behaviour, real remote or VM
deployments and clipboard permissions still require separate checks. Do not
point fixtures at live sessions or include secrets in logs or public reports.

<details>
<summary>Test and verification index by behaviour</summary>

Paths in the second column are relative to [tests/](tests/). The last column
links the corresponding contracts where one exists.

| Area | Tests and fixtures | Contracts |
| --- | --- | --- |
| Scrollback, redraw and selection | `test_interaction.py`, `test_scroll_redraw.py`, `test_native_selection.py`, `test_rectangle_selection.py`, `test_hyperlinks.py` | [Selection](verification/terminal-selection.json), [boxes](verification/rectangular-selection.json) |
| Size and reflow | `test_active_sizing.py`, `test_sizing.py`, `test_reading_position.py`, `reading_position_workload.py`, `pi_resize_workload.mjs`, `reflow_workload.mjs` | [Sizing](verification/active-sizing.json), [reading position](verification/reading-position.json) |
| Clipboard and attachment hooks | `test_application_clipboard.py`, `test_codex_clipboard.py`, `test_attach_hooks.py` | [Clipboard](verification/application-clipboard.json) |
| Agent input, detach and reconnect | `test_viewer_quit.py`, `workload.py`, `loopback_harness.py` | [Viewer quit](verification/pane-viewer-quit.json) |
| Titles, config contents and link migration | `test_config.py`, `test_repo_paths.py` | [Titles](verification/terminal-titles.json), [config relocation](verification/config-relocation.json) |
| Colours and frame delivery | `test_indexed_colours.py`, `test_synchronized_output.py` | |
| CLI, install and source snapshots | `test_cli.py`, `test_compat_cli.py`, `test_source_build.py`, `test_native_resize.py` | [Build](verification/native-build.json) |
| Source identity and counter migration | `test_build_identity.py`, `test_fork_version.py`, `test-history-versioning.py` | [Identity](verification/build-identity.json) |
| Isolation and evidence checks | `conftest.py`, `terminal_harness.py`, `test_test_infrastructure.py`, `test_vte_history_readout.py`, `test_verification_inventory.py` | [Inventory policy](verification.json) |
| Emulator hosts | `oracles/vte.py`, `oracles/prepare_termux.py`, [Java host and substitutes](tests/oracles/java/) for `Oracle.java`, `TerminalSession.java`, `Color.java`, `Base64.java` and `Log.java` | |

</details>

## Compare or export the fork

From the repository root, inspect **all tracked changes**, including edits
not yet committed, or export **one patch per committed change**:

```sh
base=$(cat FORK-BASE)
git -C "$PWD" diff --stat "$base"
git -C "$PWD" diff "$base" -- '*.c' '*.h' tmux.1
mkdir -p patches
output=$(mktemp -d patches/series.XXXXXX)
git -C "$PWD" format-patch --full-index --binary --output-directory "$output" "$base"..HEAD
```

Apply the numbered patches in order with `git am` on the matching upstream
base. The export excludes uncommitted edits and the contents of external
symlink targets. The build uses the source tree, never the exported patches.
