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
            let request = VNRecognizeTextRequest()
            request.recognitionLevel = .accurate
            request.usesLanguageCorrection = false
            let supported = try request.supportedRecognitionLanguages()
            request.recognitionLanguages = ["en-US", "ja-JP", "zh-Hans", "zh-Hant", "ko-KR"].filter(supported.contains)
            try VNImageRequestHandler(cgImage: image).perform([request])
            var lines = [[String:Any]]()
            for result in request.results ?? [] {
                let box = result.boundingBox
                guard box.midY < 0.16 || box.midX > 0.58 else { continue }
                guard let text = result.topCandidates(1).first else { continue }
                lines.append(["text":text.string, "x":box.minX, "y":box.midY,
                              "confidence":text.confidence])
            }
            emit(["lines":lines])
        } catch { emit(["error":"screen_or_ocr_unavailable", "code":(error as NSError).code]) }
    }
}
