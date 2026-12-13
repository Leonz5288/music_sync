import AppKit
import Foundation
import ScreenCaptureKit
import Vision

func emit(_ object: [String: Any]) {
    if let data = try? JSONSerialization.data(withJSONObject: object) {
        FileHandle.standardOutput.write(data)
    }
}

// Read a single Spotify window. Never include other apps or persist pixels.
@main struct PlayingQuality {
    static func main() async {
        _ = NSScreen.screens
        do {
            let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: false)
            let windows = content.windows.filter {
                $0.owningApplication?.bundleIdentifier == "com.spotify.client" &&
                $0.windowLayer == 0 && $0.frame.width > 500 && $0.frame.height > 300
            }
            guard let window = windows.max(by: {
                $0.frame.width*$0.frame.height < $1.frame.width*$1.frame.height
            }) else { emit(["error":"no_spotify_window"]); return }
            let filter = SCContentFilter(desktopIndependentWindow: window)
            let config = SCStreamConfiguration()
            config.width = Int(window.frame.width*2)
            config.height = Int(window.frame.height*2)
            config.showsCursor = false
            config.ignoreShadowsSingleWindow = true
            let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
            var lines = [[String:Any]]()
            func scan(_ pixels: CGImage, languages: [String], scale: Double, name: String) throws {
                let request = VNRecognizeTextRequest()
                request.recognitionLevel = .accurate
                request.usesLanguageCorrection = false
                let supported = try request.supportedRecognitionLanguages()
                request.recognitionLanguages = languages.filter(supported.contains)
                try VNImageRequestHandler(cgImage: pixels).perform([request])
                for result in request.results ?? [] {
                    let box = result.boundingBox
                    let y = box.midY * scale
                    guard y < 0.16 || box.midX > 0.58 else { continue }
                    guard let text = result.topCandidates(1).first else { continue }
                    lines.append(["text":text.string, "x":box.minX, "y":y,
                                  "confidence":text.confidence, "pass":name])
                }
            }
            try scan(image, languages:["en-US", "ja-JP", "zh-Hans", "zh-Hant", "ko-KR"], scale:1, name:"full")
            let height = image.height / 6
            if let bar = image.cropping(to: CGRect(x:0, y:image.height-height,
                                                   width:image.width, height:height)) {
                for language in ["zh-Hant", "zh-Hans", "en-US"] {
                    try? scan(bar, languages:[language], scale:Double(height)/Double(image.height), name:language)
                }
            }
            emit(["lines":lines])
        } catch { emit(["error":"screen_or_ocr_unavailable", "code":(error as NSError).code]) }
    }
}
