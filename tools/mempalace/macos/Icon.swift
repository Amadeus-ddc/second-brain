import AppKit

// The same rising sun, headlands and open pages as the browser mark.
let output = URL(fileURLWithPath: CommandLine.arguments[1])
func color(_ rgb: Int) -> NSColor {
  return NSColor(
    srgbRed: CGFloat(rgb >> 16) / 255, green: CGFloat(rgb >> 8 & 255) / 255,
    blue: CGFloat(rgb & 255) / 255, alpha: 1)
}
func makeIcon(_ size: Int) throws -> Data {
  let rep = NSBitmapImageRep(
    bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size, bitsPerSample: 8,
    samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0,
    bitsPerPixel: 0)!
  let ctx = NSGraphicsContext(bitmapImageRep: rep)!
  NSGraphicsContext.saveGraphicsState()
  defer { NSGraphicsContext.restoreGraphicsState() }
  NSGraphicsContext.current = ctx
  let c = ctx.cgContext
  c.translateBy(x: 0, y: CGFloat(size))
  c.scaleBy(x: CGFloat(size) / 1024, y: -CGFloat(size) / 1024)
  let rect = NSRect(x: 95, y: 86, width: 834, height: 834)
  let tile = NSBezierPath(roundedRect: rect, xRadius: 194, yRadius: 194)
  c.saveGState()
  c.setShadow(
    offset: CGSize(width: 0, height: -14), blur: 26,
    color: NSColor.black.withAlphaComponent(0.23).cgColor)
  color(0x123c35).setFill()
  tile.fill()
  c.restoreGState()
  NSGradient(starting: color(0x33685a), ending: color(0x103b34))!.draw(in: tile, angle: 90)
  color(0x91a490).withAlphaComponent(0.35).setStroke()
  tile.lineWidth = 3
  tile.stroke()
  let sun = NSBezierPath(ovalIn: NSRect(x: 421, y: 205, width: 232, height: 232))
  NSGradient(starting: color(0xffbd7d), ending: color(0xf57946))!.draw(in: sun, angle: 90)
  let page = color(0xf9ebc9)
  page.setFill()
  let mountains = NSBezierPath()
  mountains.move(to: NSPoint(x: 177, y: 478))
  mountains.curve(
    to: NSPoint(x: 410, y: 390), controlPoint1: NSPoint(x: 258, y: 482),
    controlPoint2: NSPoint(x: 337, y: 435))
  mountains.line(to: NSPoint(x: 528, y: 472))
  mountains.curve(
    to: NSPoint(x: 687, y: 443), controlPoint1: NSPoint(x: 579, y: 504),
    controlPoint2: NSPoint(x: 620, y: 498))
  mountains.line(to: NSPoint(x: 764, y: 395))
  mountains.line(to: NSPoint(x: 847, y: 436))
  mountains.curve(
    to: NSPoint(x: 512, y: 587), controlPoint1: NSPoint(x: 708, y: 454),
    controlPoint2: NSPoint(x: 608, y: 505))
  mountains.curve(
    to: NSPoint(x: 177, y: 478), controlPoint1: NSPoint(x: 414, y: 532),
    controlPoint2: NSPoint(x: 302, y: 494))
  mountains.close()
  mountains.fill()
  page.setStroke()
  for i in 0..<2 {
    let inset = CGFloat(i) * 37
    let y = CGFloat(i) * 82
    let p = NSBezierPath()
    p.move(to: NSPoint(x: 192 + inset, y: 555 + y))
    p.curve(
      to: NSPoint(x: 512, y: 665 + y), controlPoint1: NSPoint(x: 309 + inset, y: 561 + y),
      controlPoint2: NSPoint(x: 417, y: 605 + y))
    p.curve(
      to: NSPoint(x: 832 - inset, y: 518 + y), controlPoint1: NSPoint(x: 610, y: 582 + y),
      controlPoint2: NSPoint(x: 705 - inset, y: 539 + y))
    p.lineWidth = size < 64 ? 41 : 36
    p.lineCapStyle = .round
    p.lineJoinStyle = .round
    p.stroke()
  }
  return rep.representation(using: .png, properties: [:])!
}
for px in [16, 32, 128, 256, 512] {
  for scale in 1...2 {
    let file = "icon_\(px)x\(px)\(scale == 2 ? "@2x" : "").png"
    try makeIcon(px * scale).write(to: output.appendingPathComponent(file))
  }
}
