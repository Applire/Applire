// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Kante: a full-width band in the company's colour. Confident, still easy to scan.

#import "kit.typ": *

#let side = 2.1cm
#let top-margin = 1.5cm

#show: base.with(d.font, 9.7, 0.64)
#set page(paper: "a4", margin: (x: side, top: top-margin, bottom: 1.7cm), footer: footer)
#show heading.where(level: 1): it => block(sticky: true, above: gap(18), below: gap(5), grid(
  columns: (auto, 1fr), column-gutter: 8pt, align: horizon,
  rect(width: 12pt, height: 3pt, fill: accent),
  text(size: size(12), weight: 700, it.body),
))

/// The band is as tall as what stands in it.
#let head = {
  set text(fill: on-accent)
  let words = {
    text(size: size(25), weight: 700, tracking: -0.3pt, d.name)
    if d.doc == "cv" {
      v(9pt)
      item(d.headline.id, whole(text(size: size(12.5), d.headline.text)))
    }
    v(11pt)
    text(size: size(8.9), d.contact.map(link-to).join([#h(0.9em)]))
  }
  let content = if d.doc == "cv" and d.photo {
    grid(columns: (1fr, auto), column-gutter: 0.9cm, words, photo(2.45cm))
  } else { words }
  layout(area => {
    let height = measure(block(width: area.width, content)).height
    place(top + left, dx: -side, dy: -top-margin,
      rect(width: 21cm, height: height + top-margin + 0.75cm, fill: accent))
    content
    v(0.75cm)
  })
}

#let entry(e) = {
  block(sticky: has(e.lines), above: gap(12), below: 0pt, {
    grid(columns: (1fr, auto), column-gutter: 1em,
      strong(e.title), text(size: size(9), fill: soft, e.dates))
    if e.place != "" { v(gap(6.4)); text(fill: accent-text, e.place) }
  })
  bullets(e.lines, marker: text(fill: accent-text, "–"))
}

#let skills() = if has(d.skills) {
  heading(d.labels.skills)
  for g in d.skills { v(gap(7)); item(g.id, [#strong(g.label): #g.items.join(", ")]) }
}

#head
#if d.doc == "letter" {
  v(gap(26))
  letter-body()
} else {
  v(gap(13))
  item(d.summary.id, text(size: size(10.2), d.summary.text))
  if d.skills_first { skills() }
  for s in main-sections {
    heading(s.title)
    for e in s.entries { entry(e) }
  }
  if not d.skills_first { skills() }
  if has(d.languages) {
    heading(d.labels.languages)
    v(gap(7)); item("languages", d.languages.join(", "))
  }
  if has(d.certificates) {
    heading(d.labels.certificates)
    for c in d.certificates {
      v(gap(7))
      item(c.id, grid(columns: (1fr, auto), c.text, text(size: size(9), fill: soft, c.date)))
    }
  }
  done
}
