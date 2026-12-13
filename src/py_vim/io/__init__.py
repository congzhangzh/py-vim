"""Files and the world outside the editor. Owner: comp-io (docs/interfaces.v1.md §5).

    files     load / save: encodings (UTF-8, BOM, UTF-16, GBK), LF / CRLF, atomic save
    location  `file:line[:col]` as agents print it
    (batch 2: follow, gutter, swap; batch 3: clipboard incl. OSC 52, big files)

Nothing here imports the UI; the engine's Buffer is the one shape files are read into.
"""
