// Copyright (C) 2026 Tobias Rosenbaum
// SPDX-License-Identifier: AGPL-3.0-or-later
//
// What all templates share. `d` is prepared by render/__init__.py; every string in it is
// plain text, never markup. `air` scales the space between things, `scale` the type.

#let d = json(bytes(sys.inputs.data))
#let accent = rgb(d.accent)
#let accent-text = rgb(d.accent_text)
#let on-accent = rgb(d.on_accent)
#let tint = rgb(d.tint)
#let ink = rgb("#1d2025")
#let soft = rgb("#555b66")
#let hair = rgb("#d5d8de")

#let size(n) = n * d.scale * 1pt
#let gap(n) = n * d.air * 1pt

/// Everything the person can click on the paper is wrapped in this. It reports where it landed.
#let item(id, body) = layout(area => {
  let height = measure(block(width: area.width, body)).height
  context {
    let at = here().position()
    [#metadata((
      id: id, page: at.page,
      x: at.x / 1pt, y: at.y / 1pt,
      w: area.width / 1pt, h: height / 1pt,
    )) <item>]
  }
  block(above: 0pt, below: 0pt, breakable: false, width: 100%, body)
})

#let done = context {
  let at = here().position()
  [#metadata((page: at.page, y: at.y / 1pt)) <end>]
}

/// What is wider than this may be broken at its hyphens after all, or it would run off the page.
#let widest = state("widest", 9cm)

#let base(font, body-size, leading, body) = {
  set document(title: d.title, author: d.name)
  set text(font: font, size: size(body-size), fill: ink, lang: d.lang, hyphenate: d.doc != "cv",
    costs: (hyphenation: 260%, runt: 300%))
  set par(leading: leading * d.air_line * 1em, spacing: 0pt, justify: false,
    linebreaks: "optimized")
  set block(spacing: 0pt)
  set strong(delta: 200)
  // Software that searches a CV does not find a word that a hyphen cut in two. That includes the
  // hyphens people write: at the end of a line, "Key-User" is read as "KeyUser".
  if d.doc == "cv" {
    show regex("\S*\w-(\w\S*| \w+)"): it => context {
      if measure(it).width < widest.get() { box(it) } else { it }
    }
    body
  } else {
    show regex(d.protected): set text(hyphenate: false)
    body
  }
}

/// For a narrow column: only what would not fit on a line may be broken.
#let narrow(content) = {
  show regex("\w{24,}"): set text(hyphenate: true)
  content
}

/// Text that must not be broken: names, addresses, labels.
#let whole(body) = text(hyphenate: false, body)

#let link-to(c) = whole(box(if c.url != "" { link(c.url, c.text) } else { c.text }))

#let bullets(lines, marker: none, indent: 10pt, space: 7.4) = {
  let mark = if marker == none { text(fill: accent-text, "•") } else { marker }
  for line in lines {
    v(gap(space))
    item(line.id, grid(columns: (indent, 1fr), mark, line.text))
  }
}

/// A station stays on one page. Only where that would tear a big hole does render/__init__.py let
/// it go on overleaf, and then two lines stand on either side.
#let station(e, above, head, lines) = {
  let mark(end) = context {
    let at = here().position()
    [#metadata((id: e.id, end: end, page: at.page, y: at.y / 1pt)) <station>]
  }
  let whole = block.with(below: 0pt, breakable: false, width: 100%)
  let n = e.lines.len()
  if e.at("split", default: false) and n >= 4 {
    whole(above: above, { mark(false); head; lines(e.lines.slice(0, 2)) })
    for line in e.lines.slice(2, n - 2) { lines((line,)) }
    whole(above: 0pt, { lines(e.lines.slice(n - 2)); mark(true) })
  } else {
    whole(above: above, { mark(false); head; lines(e.lines); mark(true) })
  }
}

#let photo(width, ratio: 4 / 3, radius: 0pt) = if d.photo {
  box(clip: true, radius: radius, width: width, height: width * ratio,
    image("photo.jpg", width: 100%, height: 100%, fit: "cover", alt: d.name))
}

#let footer = context {
  let total = counter(page).final().first()
  let n = counter(page).get().first()
  if total > 1 and n > 1 {
    set text(size: 8pt, fill: soft)
    align(right, [#d.name #h(0.6em) #n / #total])
  }
}

/// Sections in the order a reader expects them. Templates only decide how they look.
#let main-sections = d.sections
#let has(list) = list.len() > 0

#let letter-body(subject-style: it => strong(it)) = {
  let l = d.letter
  set par(leading: 0.66em * d.air_line)
  item("recipient", text(l.recipient.join("\n")))
  v(gap(22))
  align(right, l.date)
  v(gap(20))
  item(l.subject.id, subject-style(l.subject.text))
  v(gap(18))
  item(l.salutation.id, l.salutation.text)
  for p in l.paragraphs {
    v(gap(9.5))
    item(p.id, p.text)
  }
  v(gap(14))
  l.closing
  v(gap(30))
  d.name
  if has(l.enclosures) {
    v(gap(16))
    text(size: size(8.8), fill: soft, l.enclosures.join(", "))
  }
  done
}
