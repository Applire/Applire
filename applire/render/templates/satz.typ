// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// Satz: set like a good book. For law, research, finance, public service.

#import "kit.typ": *

#show: base.with(d.font, 9.9, 0.66)
#set page(paper: "a4", margin: (x: 2.5cm, top: 2.1cm, bottom: 1.9cm), footer: footer)
#show heading.where(level: 1): it => block(sticky: true, above: gap(19), below: gap(6), {
  grid(columns: (auto, 1fr), column-gutter: 10pt, align: horizon,
    text(size: size(12), weight: 400, style: "italic", fill: accent-text, it.body),
    line(length: 100%, stroke: 0.4pt + hair))
})

#let head = {
  let words = {
    text(size: size(25), weight: 400, d.name)
    if d.doc == "cv" {
      v(gap(11))
      item(d.headline.id, align(if d.photo { left } else { center },
        whole(text(size: size(11.5), style: "italic", fill: accent-text, d.headline.text))))
    }
    v(gap(12))
    text(size: size(8.9), fill: soft, d.contact.map(link-to).join(h(1.4em, weak: true)))
  }
  if d.doc == "cv" and d.photo {
    grid(columns: (1fr, auto), column-gutter: 1cm, words, photo(2.7cm))
  } else {
    align(center, words)
  }
  v(gap(13))
  line(length: 100%, stroke: 0.8pt + accent)
}

#let entry(e) = {
  block(sticky: has(e.lines), above: gap(12), below: 0pt, {
    grid(columns: (1fr, auto), column-gutter: 1em,
      strong(e.title), text(style: "italic", fill: soft, e.dates))
    if e.place != "" { v(gap(6.2)); text(fill: soft, e.place) }
  })
  bullets(e.lines, marker: text(fill: accent-text, "–"))
}

#let skills() = if has(d.skills) {
  heading(d.labels.skills)
  for g in d.skills { v(gap(7)); item(g.id, [#emph(g.label): #g.items.join(", ")]) }
}

#head
#if d.doc == "letter" {
  v(gap(24))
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
    heading(d.labels.languages)
    item("languages", d.languages.join(", "))
  }
  if has(d.certificates) {
    heading(d.labels.certificates)
    for c in d.certificates {
      v(gap(7))
      item(c.id, grid(columns: (1fr, auto), c.text, text(style: "italic", fill: soft, c.date)))
    }
  }
  done
}
