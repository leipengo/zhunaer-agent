// Reads one image from stdin. Never opens a user-provided path or URL.
import Foundation
import Vision
import ImageIO

func recognize(_ data: Data) throws -> [[String: Any]] {
    guard data.count <= 12 * 1024 * 1024,
          let src = CGImageSourceCreateWithData(data as CFData, nil),
          let type = CGImageSourceGetType(src) as String?,
          ["public.jpeg", "org.webmproject.webp", "public.png"].contains(type),
          let info = CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [CFString: Any],
          let width = info[kCGImagePropertyPixelWidth] as? Int,
          let height = info[kCGImagePropertyPixelHeight] as? Int,
          width > 0, height > 0, width <= 12000, height <= 12000,
          width * height <= 32_000_000
    else { return [] }
    let options: [CFString: Any] = [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceThumbnailMaxPixelSize: 3000,
    ]
    guard let image = CGImageSourceCreateThumbnailAtIndex(src, 0, options as CFDictionary)
    else { return [] }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans", "zh-Hant", "en-US"]
    request.usesLanguageCorrection = false
    request.minimumTextHeight = 0.006
    try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
    var result: [[String: Any]] = []
    for observation in (request.results ?? []).prefix(200) {
        guard let candidate = observation.topCandidates(1).first,
              candidate.confidence >= 0.35 else { continue }
        let rect = observation.boundingBox
        result.append([
            "text": String(candidate.string.prefix(72)),
            "x": rect.minX, "y": 1 - rect.maxY,
            "w": rect.width, "h": rect.height,
        ])
    }
    return result
}

let bytes = FileHandle.standardInput.readDataToEndOfFile()
let rows = (try? recognize(bytes)) ?? []
let encoded = (try? JSONSerialization.data(withJSONObject: rows)) ?? Data("[]".utf8)
FileHandle.standardOutput.write(encoded)
