import Foundation
import PDFKit
import AppKit
// usage: pdfrender in.pdf outprefix maxWidth [pages comma-separated, 1-based]
let a = CommandLine.arguments
guard let doc = PDFDocument(url: URL(fileURLWithPath: a[1])) else { print("open fail"); exit(1) }
let prefix = a[2]; let maxW = CGFloat(Double(a[3]) ?? 1200)
var pages = Array(1...doc.pageCount)
if a.count > 4 { pages = a[4].split(separator: ",").compactMap { Int($0) } }
for p in pages {
  guard let page = doc.page(at: p-1) else { continue }
  let b = page.bounds(for: .mediaBox)
  let r = page.rotation
  var w = b.width, h = b.height
  if r == 90 || r == 270 { swap(&w, &h) }
  let s = maxW / w
  let img = page.thumbnail(of: CGSize(width: w*s, height: h*s), for: .mediaBox)
  guard let tiff = img.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
        let png = rep.representation(using: .png, properties: [:]) else { continue }
  try! png.write(to: URL(fileURLWithPath: "\(prefix)_p\(String(format: "%02d", p)).png"))
}
print("done \(doc.pageCount)")
