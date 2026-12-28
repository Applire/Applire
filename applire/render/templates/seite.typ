// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Seite: a tinted side column for what is looked up, a main column for what is read.
// Read by software in this order: name and headline, contact and skills, then the career.

#import "kit.typ": *

#let column = 6.1cm
#let pad-x = 0.85cm
#let top-margin = 1.6cm

#show: base.with(d.font, 10.1, 0.6)
#set page(
  paper: "a4",
  margin: (left: column + 0.95cm, right: 1.6cm, top: top-margin, bottom: 1.6cm),
  background: place(left, rect(width: column, height: 100%, fill: tint)),
  footer: footer,
)
#show heading.where(level: 1): it => block(sticky: true, above: gap(17), below: gap(6),
  text(size: size(12.5), weight: 600, fill: accent-text, it.body))
#let entry(e) = {
  block(sticky: has(e.lines), above: gap(11.5), below: 0pt, {
    grid(columns: (1fr, auto), column-gutter: 1em,
      strong(e.title), text(size: size(9.2), fill: soft, e.dates))
    if e.place != "" { v(gap(6.2)); text(fill: soft, e.place) }
  })
  bullets(e.lines)
}

#let aside = place(top + left, dx: -column - 0.95cm + pad-x, block(width: column - 1.75 * pad-x, {
  set text(size: size(9.4))
  show heading: it => block(sticky: true, above: gap(17), below: gap(6),
    text(size: size(10.4), weight: 600, fill: accent-text, it.body))
  if d.doc == "cv" and d.photo { photo(3.3cm, radius: 3pt); v(gap(2)) }
  heading(d.labels.contact)
  for c in d.contact { v(gap(6.4)); if c.url == "" { c.text.split(", ").map(whole).join(linebreak()) } else { link-to(c) } }
  if d.doc == "cv" {
    if has(d.skills) {
      heading(d.labels.skills)
      for g in d.skills {
        v(gap(8))
        item(g.id, [#whole(text(fill: soft, size: size(8.8), g.label)) \ #narrow(g.items.join(", "))])
      }
    }
    if has(d.languages) {
      heading(d.labels.languages)
      item("languages", d.languages.join("\n"))
    }
    if has(d.certificates) {
      heading(d.labels.certificates)
      for c in d.certificates {
        v(gap(7))
        item(c.id, [#narrow(c.text)#if c.date != "" [ #text(fill: soft, c.date)]])
      }
    }
  }
}))

#text(size: size(25), weight: 600, tracking: -0.2pt, d.name)
// The side column comes after the headline: right after the name, software reads "Lena Brandt Contact".
#if d.doc == "letter" {
  aside
  v(gap(34))
  letter-body()
} else {
  v(gap(11))
  item(d.headline.id, whole(text(size: size(12.8), fill: accent-text, d.headline.text)))
  aside
  v(gap(15))
  item(d.summary.id, d.summary.text)
  for s in main-sections {
    heading(s.title)
    for e in s.entries { entry(e) }
  }
  done
}
