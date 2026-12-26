# Scrollshot

Press **Ctrl+Shift+Y** or click the Scrollshot toolbar button to copy the full page as a PNG. Paste it with **Ctrl+V**.

To keep a file too, open Scrollshot’s preferences in Firefox and turn on **Also save a PNG to Downloads**. Downloads are off by default.

If a chat changes while Scrollshot works, it keeps the completed portion and warns you if it cannot continue. On Discord, capture starts at the first visible message and runs toward the newest. If Discord stops loading or the chat exceeds the clipboard limit, Scrollshot keeps what fits and tells you where it stopped.

For a very tall document, Scrollshot scales the full page down to fit the clipboard. With downloads enabled, it saves numbered PNGs at full resolution.

If you’re updating from 1.0, Firefox will ask you to approve “Input data to the clipboard” before installing the update.

To install Scrollshot, open the [latest release](https://github.com/toshiotomikawa/scrollshot/releases/latest) in Firefox and select the .xpi file.

## Changelog

### Unreleased

Scrollshot now warns when it copies a page at less than half size. On long Discord captures at 175% zoom, Discord may fail to reload your reading position. If the capture also stops early, Scrollshot reports both problems.
