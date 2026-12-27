// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Klar: dates in the margin, everything else in one calm column. The safe choice.

#import "kit.typ": *

#let dates-width = 2.75cm
#let gutter = 0.55cm

#show: base.with(d.font, 10.4, 0.6)
#set page(paper: "a4", margin: (x: 2.1cm, top: 1.9cm, bottom: 1.7cm), footer: footer)
#show heading.where(level: 1): it => block(sticky: true, above: gap(17), below: gap(7), {
  stack(spacing: 5.5pt,
    text(size: size(11.5), weight: 600, fill: accent-text, it.body),
    line(length: 100%, stroke: 0.6pt + accent))
})

#let head = grid(
  columns: (1fr, auto), column-gutter: 0.8cm,
  {
    text(size: size(26), weight: 600, tracking: -0.2pt, d.name)
    if d.doc == "cv" {
      v(gap(11))
      item(d.headline.id, whole(text(size: size(13), fill: accent-text, d.headline.text)))
    }
    v(gap(12))
    set text(size: size(9.6), fill: soft)
    d.contact.map(link-to).join(h(1.4em, weak: true))
  },
  if d.doc == "cv" { photo(2.9cm) },
)

#let entry(e) = {
  block(sticky: has(e.lines), above: gap(11.5), below: 0pt, grid(
    columns: (dates-width, 1fr), column-gutter: gutter,
    text(size: size(9.4), fill: soft, e.dates),
    [#strong(e.title)#if e.place != "" [\ #text(fill: soft, e.place)]],
  ))
  pad(left: dates-width + gutter, bullets(e.lines))
}

#let row(id, label, body) = item(id, grid(
  columns: (dates-width, 1fr), column-gutter: gutter,
  whole(text(size: size(9.4), fill: soft, label)), body,
))

#let skills() = if has(d.skills) {
  heading(d.labels.skills)
  for g in d.skills { v(gap(7.4)); row(g.id, g.label, g.items.join(", ")) }
}

#head
#if d.doc == "letter" {
  v(gap(30))
  letter-body()
} else {
  v(gap(12))
  item(d.summary.id, d.summary.text)
  if d.skills_first { skills() }
  for s in main-sections {
    heading(s.title)
    for e in s.entries { entry(e) }
  }
  if not d.skills_first { skills() }
  if has(d.languages) {
    v(gap(7.4))
    row("languages", d.labels.languages, d.languages.join(", "))
  }
  if has(d.certificates) {
    heading(d.labels.certificates)
    for c in d.certificates { v(gap(7.4)); row(c.id, c.date, c.text) }
  }
  done
}
