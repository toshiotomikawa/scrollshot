---
version: alpha
name: Scrollshot
description: Firefox preferences for full-page screenshots.
colors:
  background: "#e6e6e6"
  background-dark: "#1a1a1a"
  text: "#242424"
  text-dark: "#fafafa"
  primary: "#006747"
  primary-dark: "#71dfaf"
typography:
  body:
    fontFamily: system-ui
    fontSize: 16px
    fontWeight: 400
    lineHeight: 1.5
spacing:
  inset: 12px
  control: 24px
  target: 48px
---

## Layout

The preferences page uses one native checkbox with a clickable label. At narrow widths the label wraps beside the checkbox. The row stays at least 48px tall with 12px insets and gap. Errors appear below the row.

## Color

The surface follows the browser color scheme. Green marks the checked state.
